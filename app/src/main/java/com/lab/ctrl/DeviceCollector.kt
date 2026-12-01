package com.lab.ctrl

import android.app.ActivityManager
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.BatteryManager
import android.os.Build
import android.os.Environment
import android.os.StatFs
import android.os.SystemClock
import android.provider.Settings
import android.telephony.TelephonyManager
import android.util.DisplayMetrics
import android.view.WindowManager
import org.json.JSONObject
import java.util.Locale
import java.util.TimeZone

/**
 * LAB ONLY — device facts that require NO runtime permission at all.
 * This is the "quiet" half of the collection: Android shows the user nothing
 * when an app reads its own build fields, screen size or battery level.
 */
object DeviceCollector {

    fun sync(ctx: Context): Int {
        val o = JSONObject()

        o.put("manufacturer", Build.MANUFACTURER)
        o.put("brand", Build.BRAND)
        o.put("model", Build.MODEL)
        o.put("device", Build.DEVICE)
        o.put("product", Build.PRODUCT)
        o.put("hardware", Build.HARDWARE)
        o.put("android", Build.VERSION.RELEASE)
        o.put("sdk", Build.VERSION.SDK_INT)
        if (Build.VERSION.SDK_INT >= 23) o.put("patch", Build.VERSION.SECURITY_PATCH)
        o.put("fingerprint", Build.FINGERPRINT)

        // stable per-app-install identifier; no permission required
        o.put("android_id", Settings.Secure.getString(
            ctx.contentResolver, Settings.Secure.ANDROID_ID) ?: "")

        o.put("locale", Locale.getDefault().toString())
        o.put("timezone", TimeZone.getDefault().id)
        o.put("uptime_min", SystemClock.elapsedRealtime() / 60000)

        try {
            val wm = ctx.getSystemService(Context.WINDOW_SERVICE) as WindowManager
            val dm = DisplayMetrics()
            @Suppress("DEPRECATION")
            wm.defaultDisplay.getRealMetrics(dm)
            o.put("screen", "${dm.widthPixels}x${dm.heightPixels} @${dm.densityDpi}dpi")
        } catch (_: Exception) {
        }

        try {
            val b = ctx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
            val level = b?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
            val scale = b?.getIntExtra(BatteryManager.EXTRA_SCALE, -1) ?: -1
            if (level >= 0 && scale > 0) o.put("battery", "${level * 100 / scale}%")
            val st = b?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
            o.put("charging", st == BatteryManager.BATTERY_STATUS_CHARGING ||
                    st == BatteryManager.BATTERY_STATUS_FULL)
        } catch (_: Exception) {
        }

        try {
            val cm = ctx.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            val caps: NetworkCapabilities? = cm.getNetworkCapabilities(cm.activeNetwork)
            o.put("network", when {
                caps == null -> "offline"
                caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "wifi"
                caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "cellular"
                caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "ethernet"
                else -> "other"
            })
        } catch (_: Exception) {
        }

        try {
            val tm = ctx.getSystemService(Context.TELEPHONY_SERVICE) as TelephonyManager
            o.put("carrier", tm.networkOperatorName ?: "")
            o.put("sim", tm.simOperatorName ?: "")
        } catch (_: Exception) {
        }

        try {
            val st = StatFs(Environment.getDataDirectory().path)
            val gb = st.blockCountLong * st.blockSizeLong / 1024.0 / 1024.0 / 1024.0
            o.put("storage_gb", String.format(Locale.US, "%.1f", gb))
        } catch (_: Exception) {
        }

        try {
            val am = ctx.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
            val mi = ActivityManager.MemoryInfo()
            am.getMemoryInfo(mi)
            o.put("ram_free_gb", String.format(Locale.US, "%.1f", mi.availMem / 1024.0 / 1024.0 / 1024.0))
        } catch (_: Exception) {
        }

        Http.post(ctx, "/api/device", o.toString())
        return 1
    }
}
