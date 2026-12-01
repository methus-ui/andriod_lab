package com.lab.ctrl

import android.content.Context

/**
 * LAB ONLY — settings that live on the phone, so you can change the panel URL
 * from the app instead of rebuilding the APK.
 *
 * DEFAULT_BASE is Waydroid's host bridge. On a physical phone you will replace it
 * with either your laptop's LAN address (http://192.168.1.x:8000) or a tunnel URL
 * (https://something.trycloudflare.com) — see README.
 */
object Config {

    private const val PREFS = "lab_cfg"

    const val DEFAULT_BASE = "http://192.168.240.1:8000"
    const val DEFAULT_TOKEN = ""

    private fun sp(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun base(ctx: Context): String =
        (sp(ctx).getString("base", DEFAULT_BASE) ?: DEFAULT_BASE).trimEnd('/')

    fun token(ctx: Context): String =
        sp(ctx).getString("token", DEFAULT_TOKEN) ?: DEFAULT_TOKEN

    fun save(ctx: Context, base: String, token: String) {
        sp(ctx).edit()
            .putString("base", base.trim().trimEnd('/'))
            .putString("token", token.trim())
            .apply()
    }

    fun note(ctx: Context, key: String, value: String) {
        sp(ctx).edit().putString(key, value).apply()
    }

    fun get(ctx: Context, key: String): String =
        sp(ctx).getString(key, "") ?: ""
}
