package com.clashofcommits.overlay

import android.content.Intent
import android.content.res.Configuration
import android.net.Uri
import android.os.Build
import android.provider.Settings
import com.getcapacitor.JSObject
import com.getcapacitor.Plugin
import com.getcapacitor.PluginCall
import com.getcapacitor.PluginMethod
import com.getcapacitor.annotation.CapacitorPlugin

@CapacitorPlugin(name = "Overlay")
class OverlayPlugin : Plugin() {

    @PluginMethod
    fun hasOverlayPermission(call: PluginCall) {
        val granted = Settings.canDrawOverlays(context)
        call.resolve(JSObject().put("granted", granted))
    }

    @PluginMethod
    fun requestOverlayPermission(call: PluginCall) {
        val intent = Intent(
            Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
            Uri.parse("package:${context.packageName}")
        ).apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
        context.startActivity(intent)
        call.resolve()
    }

    @PluginMethod
    fun getOverlayStatus(call: PluginCall) {
        call.resolve(
            JSObject()
                .put("running", OverlayService.isRunning)
                .put("overlayPermissionGranted", Settings.canDrawOverlays(context))
                .put("screenCaptureGranted", OverlayService.hasScreenCapture)
        )
    }

    @PluginMethod
    fun getDeviceStatus(call: PluginCall) {
        val metrics = context.resources.displayMetrics
        val orientation = if (context.resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE) {
            "landscape"
        } else {
            "portrait"
        }
        call.resolve(
            JSObject()
                .put("androidVersion", "Android ${Build.VERSION.RELEASE}")
                .put("sdkInt", Build.VERSION.SDK_INT)
                .put("widthPx", metrics.widthPixels)
                .put("heightPx", metrics.heightPixels)
                .put("orientation", orientation)
                .put("canDrawOverlays", Settings.canDrawOverlays(context))
        )
    }

    @PluginMethod
    fun startOverlay(call: PluginCall) {
        if (!Settings.canDrawOverlays(context)) {
            call.reject("Overlay permission not granted")
            return
        }
        val hudPosition = call.getString("hudPosition") ?: "center"
        val startExpanded = call.getBoolean("startExpanded") ?: false
        val act = activity as? MainActivity
        if (act == null) {
            call.reject("Activity unavailable")
            return
        }
        act.runOnUiThread {
            act.requestOverlayStart(call, hudPosition, startExpanded)
        }
    }

    @PluginMethod
    fun stopOverlay(call: PluginCall) {
        context.stopService(Intent(context, OverlayService::class.java))
        call.resolve()
    }

    @PluginMethod
    fun updateConfig(call: PluginCall) {
        if (!OverlayService.isRunning) {
            call.resolve()
            return
        }
        val intent = Intent(context, OverlayService::class.java).apply {
            action = OverlayService.ACTION_UPDATE_CONFIG
            putExtra(OverlayService.EXTRA_HUD_POSITION, call.getString("hudPosition") ?: "center")
            putExtra(OverlayService.EXTRA_START_EXPANDED, call.getBoolean("startExpanded") ?: false)
        }
        context.startService(intent)
        call.resolve()
    }

    @PluginMethod
    fun resetPosition(call: PluginCall) {
        if (!OverlayService.isRunning) {
            call.resolve()
            return
        }
        val intent = Intent(context, OverlayService::class.java).apply {
            action = OverlayService.ACTION_RESET_POSITION
        }
        context.startService(intent)
        call.resolve()
    }
}
