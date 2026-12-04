package com.clashofcommits.overlay

import android.annotation.SuppressLint
import android.app.*
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.*
import android.graphics.drawable.GradientDrawable
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.*
import android.util.Base64
import android.view.*
import android.webkit.*
import android.widget.FrameLayout
import android.widget.TextView
import androidx.core.app.NotificationCompat
import androidx.webkit.WebViewAssetLoader
import java.io.ByteArrayOutputStream
import kotlin.math.abs

class OverlayService : Service() {

    companion object {
        const val EXTRA_RESULT_CODE = "result_code"
        const val EXTRA_DATA = "data"
        const val EXTRA_HUD_POSITION = "hud_position"
        const val EXTRA_START_EXPANDED = "start_expanded"
        const val ACTION_UPDATE_CONFIG = "com.clashofcommits.overlay.UPDATE_CONFIG"
        const val ACTION_RESET_POSITION = "com.clashofcommits.overlay.RESET_POSITION"

        private const val CHANNEL_ID = "coc_ai_overlay"
        private const val NOTIF_ID = 101

        @Volatile
        var isRunning: Boolean = false
            private set

        @Volatile
        var hasScreenCapture: Boolean = false
            private set
    }

    private lateinit var windowManager: WindowManager
    private var bubbleView: View? = null
    private var bubbleParams: WindowManager.LayoutParams? = null
    private var bubbleSizePx: Int = 140
    private var hudContainer: FrameLayout? = null
    private var hudParams: WindowManager.LayoutParams? = null
    private var hudWebView: WebView? = null

    private var hudPosition: String = "center"
    private var mediaProjection: MediaProjection? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var imageReader: ImageReader? = null
    private var screenW = 1280
    private var screenH = 720
    private var screenDensity = 320

    private val mainHandler = Handler(Looper.getMainLooper())

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        windowManager = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        createNotificationChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_RESET_POSITION) {
            hudPosition = "center"
            resetBubbleAndHudPosition()
            return START_NOT_STICKY
        }

        if (intent?.action == ACTION_UPDATE_CONFIG) {
            hudPosition = intent.getStringExtra(EXTRA_HUD_POSITION) ?: hudPosition
            applyHudBounds()
            return START_NOT_STICKY
        }

        val notif = NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("CoC AI Overlay Active")
            .setContentText("Tap the floating AI bubble inside Clash of Clans")
            .setSmallIcon(android.R.drawable.ic_menu_compass)
            .setOngoing(true)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
        } else {
            startForeground(NOTIF_ID, notif)
        }
        isRunning = true

        hudPosition = intent?.getStringExtra(EXTRA_HUD_POSITION) ?: "center"
        val startExpanded = intent?.getBooleanExtra(EXTRA_START_EXPANDED, false) ?: false

        val resultCode = intent?.getIntExtra(EXTRA_RESULT_CODE, Activity.RESULT_CANCELED) ?: Activity.RESULT_CANCELED
        val data: Intent? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent?.getParcelableExtra(EXTRA_DATA, Intent::class.java)
        } else {
            @Suppress("DEPRECATION")
            intent?.getParcelableExtra(EXTRA_DATA)
        }

        if (resultCode == Activity.RESULT_OK && data != null && mediaProjection == null) {
            setupMediaProjection(resultCode, data)
        }

        if (bubbleView == null) showBubble()
        if (hudContainer == null) prepareHudWebView()
        if (startExpanded) toggleHud(true)

        return START_NOT_STICKY
    }

    private fun setupMediaProjection(resultCode: Int, data: Intent) {
        val metrics = resources.displayMetrics
        val rawW = metrics.widthPixels
        val rawH = metrics.heightPixels
        val scale = if (rawW > 1280) 1280f / rawW else 1f
        screenW = (rawW * scale).toInt().coerceAtLeast(320)
        screenH = (rawH * scale).toInt().coerceAtLeast(320)
        screenDensity = metrics.densityDpi

        val mpm = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        mediaProjection = mpm.getMediaProjection(resultCode, data)?.apply {
            hasScreenCapture = true
            registerCallback(object : MediaProjection.Callback() {
                override fun onStop() {
                    hasScreenCapture = false
                    stopSelf()
                }
            }, mainHandler)
        }

        imageReader = ImageReader.newInstance(screenW, screenH, PixelFormat.RGBA_8888, 2)
        virtualDisplay = mediaProjection?.createVirtualDisplay(
            "CoCScreenCapture",
            screenW, screenH, screenDensity,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
            imageReader!!.surface, null, null
        )
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun showBubble() {
        val dp = resources.displayMetrics.density
        bubbleSizePx = (52 * dp).toInt()

        val tv = TextView(this).apply {
            text = "AI"
            textSize = 14f
            setTextColor(Color.parseColor("#0F172A"))
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(Color.parseColor("#F59E0B"))
                setStroke((2 * dp).toInt(), Color.parseColor("#FDE68A"))
            }
            elevation = 12f
        }

        val params = WindowManager.LayoutParams(
            bubbleSizePx, bubbleSizePx,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = (16 * dp).toInt()
            y = (140 * dp).toInt()
        }

        var initX = 0; var initY = 0; var touchX = 0f; var touchY = 0f; var moved = false
        tv.setOnTouchListener { _, event ->
            val metrics = resources.displayMetrics
            val maxX = (metrics.widthPixels - bubbleSizePx).coerceAtLeast(0)
            val maxY = (metrics.heightPixels - bubbleSizePx).coerceAtLeast(0)

            when (event.action) {
                MotionEvent.ACTION_DOWN -> {
                    initX = params.x; initY = params.y
                    touchX = event.rawX; touchY = event.rawY
                    moved = false; true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = (event.rawX - touchX).toInt()
                    val dy = (event.rawY - touchY).toInt()
                    if (abs(dx) > 10 || abs(dy) > 10) moved = true
                    params.x = (initX + dx).coerceIn(0, maxX)
                    params.y = (initY + dy).coerceIn(0, maxY)
                    windowManager.updateViewLayout(tv, params)
                    true
                }
                MotionEvent.ACTION_UP -> {
                    if (!moved) toggleHud(true)
                    true
                }
                else -> false
            }
        }

        bubbleView = tv
        bubbleParams = params
        windowManager.addView(tv, params)
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun prepareHudWebView() {
        val assetLoader = WebViewAssetLoader.Builder()
            .addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(this))
            .build()

        val webView = WebView(this).apply {
            setBackgroundColor(Color.TRANSPARENT)
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            addJavascriptInterface(JsBridge(), "AndroidOverlay")
            webViewClient = object : WebViewClient() {
                override fun shouldInterceptRequest(v: WebView, req: WebResourceRequest): WebResourceResponse? {
                    return assetLoader.shouldInterceptRequest(req.url)
                }
            }
            loadUrl("https://appassets.androidplatform.net/assets/public/index.html?mode=hud")
        }

        val container = FrameLayout(this).apply {
            visibility = View.GONE
            addView(webView, FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            ))
        }

        val params = buildHudLayoutParams()
        hudWebView = webView
        hudContainer = container
        hudParams = params
        windowManager.addView(container, params)
    }

    private fun buildHudLayoutParams(): WindowManager.LayoutParams {
        val dp = resources.displayMetrics.density
        val metrics = resources.displayMetrics
        val w = (metrics.widthPixels * 0.90f).toInt().coerceAtMost((390 * dp).toInt())
        val h = (metrics.heightPixels * 0.84f).toInt().coerceAtMost((550 * dp).toInt())
        val margin = (12 * dp).toInt()

        val gravityVal = when (hudPosition) {
            "top-left" -> Gravity.TOP or Gravity.START
            "top-right" -> Gravity.TOP or Gravity.END
            "bottom-right" -> Gravity.BOTTOM or Gravity.END
            else -> Gravity.CENTER
        }

        return WindowManager.LayoutParams(
            w, h,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = gravityVal
            if (gravityVal != Gravity.CENTER) {
                x = margin
                y = margin
            }
        }
    }

    private fun applyHudBounds() {
        mainHandler.post {
            val container = hudContainer ?: return@post
            val updated = buildHudLayoutParams()
            hudParams = updated
            windowManager.updateViewLayout(container, updated)
        }
    }

    private fun resetBubbleAndHudPosition() {
        mainHandler.post {
            val dp = resources.displayMetrics.density
            bubbleParams?.let { params ->
                params.x = (16 * dp).toInt()
                params.y = (140 * dp).toInt()
                bubbleView?.let { windowManager.updateViewLayout(it, params) }
            }
            applyHudBounds()
        }
    }

    private fun toggleHud(show: Boolean) {
        mainHandler.post {
            if (show) applyHudBounds()
            hudContainer?.visibility = if (show) View.VISIBLE else View.GONE
            bubbleView?.visibility = if (show) View.GONE else View.VISIBLE
        }
    }

    inner class JsBridge {
        @JavascriptInterface
        fun minimizeHud() = toggleHud(false)

        @JavascriptInterface
        fun stopService() {
            mainHandler.post { stopSelf() }
        }

        @JavascriptInterface
        fun captureScreen() {
            mainHandler.post {
                hudContainer?.visibility = View.INVISIBLE
                bubbleView?.visibility = View.INVISIBLE
                mainHandler.postDelayed({
                    val base64 = grabFrameBase64()
                    hudContainer?.visibility = View.VISIBLE
                    val safeJs = "window.__onScreenCaptured && window.__onScreenCaptured('${base64 ?: ""}', $screenW, $screenH);"
                    hudWebView?.evaluateJavascript(safeJs, null)
                }, 90)
            }
        }
    }

    private fun grabFrameBase64(): String? {
        val reader = imageReader ?: return null
        val image = reader.acquireLatestImage() ?: return null
        return try {
            val plane = image.planes[0]
            val buffer = plane.buffer
            val pixelStride = plane.pixelStride
            val rowStride = plane.rowStride
            val rowPadding = rowStride - pixelStride * screenW
            val bmp = Bitmap.createBitmap(
                screenW + rowPadding / pixelStride, screenH, Bitmap.Config.ARGB_8888
            )
            bmp.copyPixelsFromBuffer(buffer)
            val cropped = Bitmap.createBitmap(bmp, 0, 0, screenW, screenH)
            bmp.recycle()

            val out = ByteArrayOutputStream()
            cropped.compress(Bitmap.CompressFormat.JPEG, 75, out)
            cropped.recycle()
            Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
        } catch (_: Exception) {
            null
        } finally {
            image.close()
        }
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(CHANNEL_ID, "CoC AI Overlay", NotificationManager.IMPORTANCE_LOW)
            getSystemService(NotificationManager.class).createNotificationChannel(ch)
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        isRunning = false
        hasScreenCapture = false
        bubbleView?.let { windowManager.removeView(it) }
        hudContainer?.let { windowManager.removeView(it) }
        virtualDisplay?.release()
        imageReader?.close()
        mediaProjection?.stop()
    }
}
