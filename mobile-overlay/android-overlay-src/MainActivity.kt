package com.clashofcommits.overlay

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Bundle
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import com.getcapacitor.BridgeActivity
import com.getcapacitor.PluginCall

class MainActivity : BridgeActivity() {

    private var pendingCall: PluginCall? = null
    private var pendingHudPosition: String = "center"
    private var pendingStartExpanded: Boolean = false

    private val notificationPermLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { _ ->
        launchScreenCapturePrompt()
    }

    private val screenCaptureLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val call = pendingCall
        pendingCall = null
        if (result.resultCode == Activity.RESULT_OK && result.data != null) {
            val svcIntent = Intent(this, OverlayService::class.java).apply {
                putExtra(OverlayService.EXTRA_RESULT_CODE, result.resultCode)
                putExtra(OverlayService.EXTRA_DATA, result.data)
                putExtra(OverlayService.EXTRA_HUD_POSITION, pendingHudPosition)
                putExtra(OverlayService.EXTRA_START_EXPANDED, pendingStartExpanded)
            }
            ContextCompat.startForegroundService(this, svcIntent)
            call?.resolve()
        } else {
            call?.reject("Screen capture permission denied")
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        registerPlugin(OverlayPlugin::class.java)
        super.onCreate(savedInstanceState)
    }

    fun requestOverlayStart(call: PluginCall, hudPosition: String, startExpanded: Boolean) {
        pendingCall = call
        pendingHudPosition = hudPosition
        pendingStartExpanded = startExpanded
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED
        ) {
            notificationPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        } else {
            launchScreenCapturePrompt()
        }
    }

    private fun launchScreenCapturePrompt() {
        val mpm = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        screenCaptureLauncher.launch(mpm.createScreenCaptureIntent())
    }
}
