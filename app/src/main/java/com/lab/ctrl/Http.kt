package com.lab.ctrl

import android.content.Context
import android.util.Log
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/**
 * LAB ONLY — one place that talks to the panel, so every request carries the
 * token and every failure is visible (the old version swallowed everything).
 */
object Http {

    private const val TAG = "LabSync"
    private const val TIMEOUT = 15_000

    /**
     * POSTs [body] as JSON. Throws IOException on any failure so the caller can report
     * it — but first parks the payload in the Outbox, so a panel that is down for a
     * day or a week does not cost us the data that changed in the meantime.
     */
    fun post(ctx: Context, path: String, body: String) {
        try {
            send(ctx, path, body)
        } catch (e: IOException) {
            Outbox.queue(ctx, path, body)
            throw e
        }
    }

    /** Raw POST, no queueing. The Outbox calls this so a failure cannot loop. */
    fun send(ctx: Context, path: String, body: String) {
        val url = Config.base(ctx) + path
        val conn = (URL(url).openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            doOutput = true
            connectTimeout = TIMEOUT
            readTimeout = TIMEOUT
            setRequestProperty("Content-Type", "application/json")
            setRequestProperty("User-Agent", "LabSync/1.0 (own device)")
            setRequestProperty("X-Device-Id", Config.deviceId(ctx))
            setRequestProperty("X-Device-Label", Config.deviceLabel(ctx))
            val t = Config.token(ctx)
            if (t.isNotEmpty()) setRequestProperty("X-Lab-Token", t)
        }

        try {
            conn.outputStream.use { it.write(body.toByteArray()) }

            val code = conn.responseCode
            if (code !in 200..299) {
                val detail = try {
                    conn.errorStream?.bufferedReader()?.use { it.readText() }?.take(200)
                } catch (_: Exception) {
                    null
                }
                throw IOException("HTTP $code from $path ${detail ?: ""}".trim())
            }
            conn.inputStream?.close()
            Log.d(TAG, "ok $path (${body.length} bytes)")
        } finally {
            conn.disconnect()
        }
    }
}
