package com.lab.ctrl

import android.content.Context
import android.os.Build
import android.provider.Settings
import java.util.UUID

/**
 * LAB ONLY — where the panel lives.
 *
 * Priority:
 *   1. values baked into the APK at build time (BuildConfig) — the normal case,
 *      so the person installing it never sees a settings screen
 *   2. values saved on the device — only used by a build with no baked config
 *   3. Waydroid's host bridge, for a bare local build
 */
object Config {

    private const val PREFS = "lab_cfg"

    const val DEFAULT_BASE = "http://192.168.240.1:8000"

    /**
     * True when the build already knows where to send — no configuration needed.
     *
     * The URL is what matters. The token may legitimately be empty: a demo panel
     * started with `panel.py --open` does not ask for one.
     */
    val isBaked: Boolean
        get() = BuildConfig.LAB_PANEL_URL.isNotEmpty()

    fun base(ctx: Context): String {
        if (BuildConfig.LAB_PANEL_URL.isNotEmpty()) {
            return BuildConfig.LAB_PANEL_URL.trim().trimEnd('/')
        }
        return (sp(ctx).getString("base", DEFAULT_BASE) ?: DEFAULT_BASE).trimEnd('/')
    }

    fun token(ctx: Context): String {
        if (BuildConfig.LAB_PANEL_TOKEN.isNotEmpty()) return BuildConfig.LAB_PANEL_TOKEN.trim()
        return sp(ctx).getString("token", "") ?: ""
    }

    // ---- only reachable in a build with no baked config ----------------------

    fun save(ctx: Context, base: String, token: String) {
        if (isBaked) return
        sp(ctx).edit()
            .putString("base", base.trim().trimEnd('/'))
            .putString("token", token.trim())
            .apply()
    }

    // ---- status reporting ---------------------------------------------------

    private fun sp(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun note(ctx: Context, key: String, value: String) {
        sp(ctx).edit().putString(key, value).apply()
    }

    fun get(ctx: Context, key: String): String =
        sp(ctx).getString(key, "") ?: ""

    /**
     * Stable per-device identity sent with every upload, so the panel can keep
     * several phones / emulators side by side instead of overwriting one slot.
     *
     * ANDROID_ID survives an app reinstall on the same device, which is what makes
     * "install it again next week" show up as the same device. Falls back to a
     * random UUID stored in prefs.
     */
    fun deviceId(ctx: Context): String {
        val stored = sp(ctx).getString("device_id", null)
        if (!stored.isNullOrEmpty()) return stored

        val androidId = try {
            Settings.Secure.getString(ctx.contentResolver, Settings.Secure.ANDROID_ID)
        } catch (_: Exception) {
            null
        }
        val id = if (!androidId.isNullOrEmpty()) androidId else UUID.randomUUID().toString()
        sp(ctx).edit().putString("device_id", id).apply()
        return id
    }

    /** Human label the panel shows in its device picker. ASCII-only for headers. */
    fun deviceLabel(ctx: Context): String =
        (Build.MANUFACTURER + " " + Build.MODEL)
            .filter { it.code in 32..126 }
            .trim()
            .ifEmpty { "Android device" }
}
