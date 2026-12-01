package com.lab.ctrl

import android.content.ContentUris
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream

/**
 * LAB ONLY — the most recent images from MediaStore, as metadata + a 480 px
 * thumbnail each. No CAMERA permission is involved: these are images that
 * already exist on the phone.
 *
 * Incremental: remembers the newest DATE_ADDED it has sent, so each cycle only
 * uploads what is new instead of the whole library.
 */
object PhotoCollector {

    // How much one cycle sends. The walk is incremental (oldest-first after the
    // cursor), so a library bigger than this arrives over several 60 s cycles
    // instead of in one enormous POST.
    private const val MAX_ITEMS = 150
    private const val MAX_BYTES = 6_000_000   // ~6 MB of base64 thumbnails per upload
    private const val THUMB_PX = 480
    private const val SINCE_KEY = "photo_since"

    fun sync(ctx: Context): Int {
        val since = Config.get(ctx, SINCE_KEY).toLongOrNull() ?: 0L
        val arr = JSONArray()
        var newest = since
        var bytes = 0

        val proj = mutableListOf(
            MediaStore.Images.Media._ID,
            MediaStore.Images.Media.DISPLAY_NAME,
            MediaStore.Images.Media.SIZE,
            MediaStore.Images.Media.DATE_TAKEN,
            MediaStore.Images.Media.DATE_ADDED,
            MediaStore.Images.Media.WIDTH,
            MediaStore.Images.Media.HEIGHT,
            MediaStore.Images.Media.LATITUDE,      // filled in by the system from EXIF
            MediaStore.Images.Media.LONGITUDE
        )
        if (Build.VERSION.SDK_INT >= 29) proj.add(MediaStore.Images.Media.RELATIVE_PATH)
        else proj.add(MediaStore.Images.Media.DATA)

        val iId = 0
        val iName = 1
        val iSize = 2
        val iTaken = 3
        val iAdded = 4
        val iW = 5
        val iH = 6
        val iLat = 7
        val iLon = 8
        val iPath = 9

        ctx.contentResolver.query(
            MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
            proj.toTypedArray(),
            "${MediaStore.Images.Media.DATE_ADDED} > ?",
            arrayOf(since.toString()),
            "${MediaStore.Images.Media.DATE_ADDED} ASC"
        )?.use { c ->
            var n = 0
            while (n < MAX_ITEMS && c.moveToNext()) {
                // stop before the payload gets silly; the cursor keeps our place
                val id = c.getLong(iId)
                val added = c.getLong(iAdded)
                val uri = ContentUris.withAppendedId(
                    MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id)

                val thumb = try {
                    thumb(ctx, uri)
                } catch (_: Exception) {
                    ""
                }
                if (n > 0 && bytes + thumb.length > MAX_BYTES) break
                bytes += thumb.length

                arr.put(JSONObject().apply {
                    put("name", c.getString(iName) ?: "")
                    put("bytes", c.getLong(iSize))
                    put("taken", c.getLong(iTaken))
                    put("added", added)
                    put("w", c.getInt(iW))
                    put("h", c.getInt(iH))
                    put("lat", c.getDouble(iLat))
                    put("lon", c.getDouble(iLon))
                    put("path", c.getString(iPath) ?: "")
                    put("thumb", thumb)
                })

                if (added > newest) newest = added
                n++
            }
        }

        if (arr.length() == 0) return 0
        Http.post(ctx, "/api/photos", arr.toString())
        Config.note(ctx, SINCE_KEY, newest.toString())
        return arr.length()
    }

    /** Downscale to <= THUMB_PX on the long edge, re-encode as JPEG, base64. */
    private fun thumb(ctx: Context, uri: Uri): String {
        val probe = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        ctx.contentResolver.openInputStream(uri)?.use {
            BitmapFactory.decodeStream(it, null, probe)
        }
        if (probe.outWidth <= 0 || probe.outHeight <= 0) return ""

        var scale = 1
        while (probe.outWidth / scale > THUMB_PX || probe.outHeight / scale > THUMB_PX) scale *= 2

        val opts = BitmapFactory.Options().apply { inSampleSize = scale }
        // Non-null declared type on purpose: the `?: return ""` below guarantees it,
        // and declaring it `Bitmap?` would stop Kotlin from smart-casting after the elvis.
        val bmp: Bitmap = ctx.contentResolver.openInputStream(uri)?.use {
            BitmapFactory.decodeStream(it, null, opts)
        } ?: return ""

        ByteArrayOutputStream().use { bos ->
            bmp.compress(Bitmap.CompressFormat.JPEG, 70, bos)
            bmp.recycle()
            return Base64.encodeToString(bos.toByteArray(), Base64.NO_WRAP)
        }
    }
}
