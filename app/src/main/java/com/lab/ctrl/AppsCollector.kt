package com.lab.ctrl

import android.content.Context
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import org.json.JSONArray
import org.json.JSONObject

/**
 * LAB ONLY — the installed-app inventory.
 *
 * Needs QUERY_ALL_PACKAGES on API 30+ (targetSdk here is 30, so the filter
 * applies). There is no runtime dialog for it: it is a manifest-level
 * "sensitive" permission, which is exactly why Play restricts it and why
 * sideloaded apps get it for free.
 */
object AppsCollector {

    @Suppress("DEPRECATION")
    fun sync(ctx: Context): Int {
        val pm = ctx.packageManager
        val arr = JSONArray()

        for (pi in pm.getInstalledPackages(0)) {
            val ai = pi.applicationInfo ?: continue
            val system = (ai.flags and ApplicationInfo.FLAG_SYSTEM) != 0
            arr.put(JSONObject().apply {
                put("pkg", pi.packageName)
                put("label", try {
                    pm.getApplicationLabel(ai).toString()
                } catch (_: Exception) {
                    pi.packageName
                })
                put("version", pi.versionName ?: "")
                put("system", system)
                put("installed", pi.firstInstallTime)
                put("updated", pi.lastUpdateTime)
            })
        }

        Http.post(ctx, "/api/apps", arr.toString())
        return arr.length()
    }
}
