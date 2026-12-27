package com.suravidl.app

import android.Manifest
import android.app.Activity
import android.content.ClipData
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Process
import android.provider.Settings
import android.util.Log
import android.view.ViewGroup
import java.util.Locale
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/** Kiosk for the engine's web UI (same UI as desktop — served at 127.0.0.1:8787). */
class MainActivity : AppCompatActivity() {
    private lateinit var webView: WebView

    /** Set once the engine's UI is on screen: a shared link can only be handed
     *  to a page that exists yet. */
    private var pageLoaded = false

    /** Set as soon as loadEngineUi() hands the verified engine HTML to the
     *  WebView. loadDataWithBaseURL does not always report a base URL that
     *  starts with engineOrigin() in onPageFinished (some WebViews report
     *  "about:blank" or null), so the flag — not URL string matching — says
     *  this page is our engine UI. */
    private var engineUiRequested = false

    /** A link shared from another app, waiting for the UI to be ready. */
    private var pendingSharedUrl: String? = null

    /** Guard so we only defer-prompt POST_NOTIFICATIONS once after the UI loads. */
    private var notifPermissionAttempted = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Abandoned gallery imports (rows left IS_PENDING when Android killed
        // the copy) are invisible to every file manager but still counted and
        // still on disk — sweep this app's own leftovers at every start
        // (v0.47.9 "the ghost").
        Thread {
            try {
                val swept = MediaLibrary.sweepPending(this)
                if (swept > 0) Log.i("suravidl", "swept $swept abandoned gallery imports")
            } catch (_: Throwable) {
            }
        }.start()
        // Android 15+ always draws edge-to-edge. Apply the system bar insets
        // ourselves so no UI ever hides behind the status/navigation bars.
        WindowCompat.setDecorFitsSystemWindows(window, false)

        webView = WebView(this)
        webView.settings.javaScriptEnabled = true
        webView.settings.domStorageEnabled = true
        webView.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView?, url: String?) {
                if (engineUiRequested) {
                    pageLoaded = true
                    deliverSharedUrl()      // a link shared while the UI was loading
                    maybeRequestNotificationPermission()
                }
            }

            /** This WebView carries the JS bridge, so it must never leave the
             *  engine: a stray link or redirect would hand the bridge to a
             *  stranger's page. Everything else opens in the real browser
             *  (v0.21.1 audit). */
            override fun shouldOverrideUrlLoading(
                view: WebView?, request: WebResourceRequest?
            ): Boolean {
                val target = request?.url?.toString() ?: return true
                if (target.startsWith(engineOrigin())) return false
                if (target.startsWith("https://")) {
                    try {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(target)))
                    } catch (_: Throwable) {
                    }
                }
                return true
            }
        }
        val savedTheme = getSharedPreferences("engine", MODE_PRIVATE)
            .getString("theme", "dark") ?: "dark"
        val savedLang = getSharedPreferences("engine", MODE_PRIVATE)
            .getString("language", "en") ?: "en"
        val initialBg = when (savedTheme) {
            "light" -> BG_LIGHT
            "amoled" -> BG_AMOLED
            else -> BG_DARK
        }
        webView.setBackgroundColor(initialBg)
        webView.addJavascriptInterface(HostBridge(), "AndroidHost")
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (!::webView.isInitialized || !pageLoaded) {
                    isEnabled = false
                    onBackPressedDispatcher.onBackPressed()
                    isEnabled = true
                    return
                }
                webView.evaluateJavascript(
                    "(function(){return (window.suravidlBack && window.suravidlBack()) || '';})()"
                ) { result ->
                    val handled = result != null &&
                        result.trim().removeSurrounding("\"") == "handled"
                    if (!handled) {
                        if (webView.canGoBack()) {
                            webView.goBack()
                        } else {
                            isEnabled = false
                            onBackPressedDispatcher.onBackPressed()
                            isEnabled = true
                        }
                    }
                }
            }
        })
        pendingSharedUrl = sharedUrlFrom(intent)
            ?: savedInstanceState?.getString(STATE_SHARED_URL)

        val root = FrameLayout(this)
        root.setBackgroundColor(initialBg)
        root.addView(webView, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        setContentView(root)

        // The UI is modern JS (optional chaining, replaceChildren, …). Android
        // 7.0 ships a 2016 WebView that cannot run it — and WebView updates
        // come from the Play Store independently of the OS, so the honest
        // thing is to look at the engine we actually got and say what to do
        // instead of painting a blank page (UI/Android review).
        val ua = try {
            WebSettings.getDefaultUserAgent(this)
        } catch (_: Throwable) {
            ""
        }
        if (!webViewCanRunTheUi(ua)) {
            webView.loadData(
                "<div style='font-family:sans-serif;padding:18px;color:#ccc'>" +
                "<h3>update Android System WebView</h3>" +
                "<p>This phone's WebView is too old to run the suravidl UI. " +
                "The engine underneath is fine — open Play Store → " +
                "<b>Android System WebView</b> → Update, then reopen " +
                "suravidl.</p></div>", "text/html", "utf-8")
            return
        }

        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val bars = insets.getInsets(
                WindowInsetsCompat.Type.systemBars()
                    or WindowInsetsCompat.Type.displayCutout()
                    or WindowInsetsCompat.Type.ime())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            insets
        }
        ViewCompat.requestApplyInsets(root)

        // Instant themed inline splash while Chaquopy unpacks and /health boots.
        webView.loadDataWithBaseURL(
            null, splashHtml(savedTheme, savedLang == "id"), "text/html", "utf-8", null)
        EngineService.registerHostActivity(this)
        ContextCompat.startForegroundService(this, Intent(this, EngineService::class.java))
        waitAndLoad(root)
    }

    /** Defer Android 13+ notification prompt until after the UI paints, with a
     *  short rationale when context helps instead of prompting over a blank splash. */
    private fun maybeRequestNotificationPermission() {
        if (notifPermissionAttempted || Build.VERSION.SDK_INT < 33) return
        if (ContextCompat.checkSelfPermission(
                this, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) {
            notifPermissionAttempted = true
            return
        }
        val prefs = getSharedPreferences("engine", MODE_PRIVATE)
        if (prefs.getBoolean(PREF_NOTIF_PROMPTED, false) &&
            !ActivityCompat.shouldShowRequestPermissionRationale(
                this, Manifest.permission.POST_NOTIFICATIONS)) {
            notifPermissionAttempted = true
            return
        }
        notifPermissionAttempted = true
        webView.postDelayed({
            if (isFinishing || isDestroyed) return@postDelayed
            if (ContextCompat.checkSelfPermission(
                    this, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) {
                return@postDelayed
            }
            val isId = prefs.getString("language", "en") == "id"
            val ask = {
                prefs.edit().putBoolean(PREF_NOTIF_PROMPTED, true).apply()
                ActivityCompat.requestPermissions(
                    this, arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
            }
            if (ActivityCompat.shouldShowRequestPermissionRationale(
                    this, Manifest.permission.POST_NOTIFICATIONS)) {
                AlertDialog.Builder(this)
                    .setTitle(if (isId) "Notifikasi unduhan" else "Download notifications")
                    .setMessage(if (isId) {
                        "Izinkan notifikasi untuk melihat progres dan tombol Jeda/Batal saat mengunduh."
                    } else {
                        "Allow notifications to show progress with Pause and Cancel controls while downloading."
                    })
                    .setPositiveButton(if (isId) "Izinkan" else "Allow") { _, _ -> ask() }
                    .setNegativeButton(if (isId) "Nanti" else "Not now") { _, _ ->
                        prefs.edit().putBoolean(PREF_NOTIF_PROMPTED, true).apply()
                    }
                    .show()
            } else {
                ask()
            }
        }, 600)
    }

    private fun splashHtml(theme: String, isId: Boolean): String {
        val (bgHex, fgHex, mutedHex, tileHex, arrowHex) = when (theme) {
            "light" -> arrayOf("#e7e4de", "#201d18", "#575248", "#14493C", "#F2E9D8")
            "amoled" -> arrayOf("#000000", "#eef0f3", "#98a2b0", "#F2E9D8", "#14493C")
            else -> arrayOf("#0f1216", "#e8eaed", "#a8b1bd", "#F2E9D8", "#14493C")
        }
        val starting = if (isId) "Menyiapkan suravidl…" else "Starting suravidl…"
        val slowNote = if (isId) {
            "Mulai pertama menyiapkan mesin — butuh beberapa detik"
        } else {
            "First start sets up the engine — takes a few seconds"
        }
        return "<!doctype html><html><head><meta charset='utf-8'>" +
            "<meta name='viewport' content='width=device-width,initial-scale=1'>" +
            "<style>" +
            "html,body{margin:0;height:100%;background:$bgHex;color:$fgHex;" +
            "font-family:sans-serif;display:flex;align-items:center;justify-content:center;}" +
            ".box{text-align:center;padding:24px;}" +
            ".mark{width:52px;height:52px;margin:0 auto 14px;display:block;" +
            "animation:breathe 1.6s ease-in-out infinite;}" +
            ".word{font-size:20px;font-weight:700;letter-spacing:.2px;}" +
            ".sub{margin-top:8px;font-size:13px;color:$mutedHex;}" +
            ".note{margin-top:12px;font-size:12px;color:$mutedHex;opacity:0;" +
            "transition:opacity .35s ease;max-width:260px;line-height:1.45;}" +
            ".note.show{opacity:.85;}" +
            "@keyframes breathe{50%{opacity:.72;}}" +
            "@media(prefers-reduced-motion:reduce){.mark{animation:none;}.note{transition:none;}}" +
            "</style></head><body><div class='box'>" +
            "<svg class='mark' viewBox='0 0 256 256' aria-hidden='true'>" +
            "<path d='M 62 8 H 194 A 54 54 0 0 1 248 62 V 194 A 54 54 0 0 1 194 248 H 62 A 54 54 0 0 1 8 194 V 62 A 54 54 0 0 1 62 8 Z' fill='$tileHex'/>" +
            "<path d='M 90 48 H 166 A 12 12 0 0 1 178 60 V 160 H 216 L 128 224 L 40 160 H 78 V 60 A 12 12 0 0 1 90 48 Z M 104 71 L 104 137 Q 104 148 113 141.6 L 157 110.4 Q 166 104 157 97.6 L 113 66.4 Q 104 60 104 71 Z' fill='$arrowHex' fill-rule='evenodd'/>" +
            "</svg>" +
            "<div class='word'>suravidl</div>" +
            "<div class='sub'>$starting</div>" +
            "<div class='note' id='n'>$slowNote</div>" +
            "</div><script>setTimeout(function(){var n=document.getElementById('n');if(n)n.className='note show';},4000);</script></body></html>"
    }

    private fun engineOrigin(): String =
        "http://127.0.0.1:${EngineService.ENGINE_PORT}/"

    /** Chrome 80 is where optional chaining and `replaceChildren` arrive —
     *  below it the UI's own JS cannot even parse. A UA with no Chrome/
     *  version (a WebView we do not recognise) is given the benefit of the
     *  doubt: a wrong refusal would be worse than a UI that might work. */
    private fun webViewCanRunTheUi(ua: String): Boolean {
        val ver = Regex("Chrome/(\\d+)").find(ua)?.groupValues?.get(1)
            ?: return true
        return (ver.toIntOrNull() ?: return true) >= 80
    }

    /** The engine page, with the shell's key: without it the engine answers 401
     *  (any app on the device can reach the loopback port, and that page
     *  carries the API token — v0.21.1 audit). */
    private fun engineUiUrl(): String {
        val key = EngineService.pageKeyOf(this)
        return if (key.isEmpty()) engineOrigin() else engineOrigin() + "?k=" + key
    }

    private fun engineToken(): String =
        getSharedPreferences("engine", MODE_PRIVATE).getString("token", "") ?: ""

    private fun writeLogQuietly(prefix: String, t: Throwable) {
        try {
            LogStore.write(this, "$prefix-${System.currentTimeMillis()}.txt",
                           t.stackTraceToString())
        } catch (_: Throwable) {
        }
    }

    /**
     * Load the engine UI — but only once the responder has proved it is our
     * engine. The port is a fixed constant and a failed bind never reaches
     * Kotlin, so an app that squatted 8787 would otherwise be handed this
     * WebView and its JS bridge. The page inlines our token; only our engine
     * knows it (v0.21.1 audit).
     */
    private fun loadEngineUi() {
        val base = engineOrigin()
        val body = try {
            val c = URL(engineUiUrl()).openConnection() as HttpURLConnection
            try {
                c.connectTimeout = 4000
                c.readTimeout = 10_000
                if (c.responseCode == 200) {
                    c.inputStream.bufferedReader().readText()
                } else null
            } finally {
                c.disconnect()
            }
        } catch (_: Throwable) {
            null
        }
        val token = engineToken()
        if (body == null || token.isEmpty() || !body.contains(token)) {
            runOnUiThread {
                webView.loadData(
                    "<div style='font-family:sans-serif;padding:16px'>" +
                    "<h3>could not load the suravidl UI</h3>" +
                    "<p style='color:#888'>Something else is answering on port " +
                    "${EngineService.ENGINE_PORT} — close it, then reopen " +
                    "suravidl.</p></div>",
                    "text/html", "utf-8")
            }
            return
        }
        runOnUiThread {
            engineUiRequested = true
            webView.loadDataWithBaseURL(base, body, "text/html", "utf-8", null)
        }
    }

    private fun waitAndLoad(root: FrameLayout) {
        thread {
            repeat(120) {  // 60 s — Python bootstrap can be slow on first run
                try {
                    val c = URL("http://127.0.0.1:${EngineService.ENGINE_PORT}/health")
                        .openConnection() as HttpURLConnection
                    try {
                        c.connectTimeout = 2000
                        if (c.responseCode == 200) {
                            val color = themeBackground()
                            runOnUiThread {
                                root.setBackgroundColor(color)
                                webView.setBackgroundColor(color)
                            }
                            // the cookie session is a nicety, not part of the
                            // boot: a damaged or foreign vault used to throw
                            // inside this loop, which reloaded the whole UI
                            // ~120 times and then showed "engine did not
                            // start" while it was running (v0.21.1 audit)
                            try {
                                restoreCookieSession()
                            } catch (t: Throwable) {
                                Log.w(SuravidlApp.TAG, "cookie restore failed", t)
                                writeLogQuietly("cookie-restore-error", t)
                                // the one failure a user can act on (re-import
                                // cookies.txt) should not be log-only
                                val msg = t.message ?: "could not restore cookies"
                                runOnUiThread {
                                    Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
                                }
                            }
                            loadEngineUi()
                            return@thread
                        }
                    } finally {
                        c.disconnect()
                    }
                } catch (_: Throwable) {
                }
                Thread.sleep(500)
            }
            runOnUiThread {
                val logs = LogStore.readAll(this).replace("&", "&amp;")
                    .replace("<", "&lt;").replace(">", "&gt;")
                val body = if (logs.isEmpty()) {
                    "<p style='color:#888'>No log recorded. A copy would be at " +
                    "Android/media/com.suravidl.app/logs/</p>"
                } else {
                    "<p style='color:#888'>Log (also saved at " +
                    "Android/media/com.suravidl.app/logs/ — please share it):</p>" +
                    "<pre style='white-space:pre-wrap;font-size:11px'>$logs</pre>"
                }
                webView.loadData(
                    "<div style='font-family:sans-serif;padding:16px'>" +
                    "<h3>suravidl engine did not start</h3>$body</div>",
                    "text/html", "utf-8")
            }
        }
    }

    /** Colour of the strip behind the system bars, matched to the saved theme. */
    private fun themeBackground(): Int = try {
        val prefs = getSharedPreferences("engine", MODE_PRIVATE)
        val token = prefs.getString("token", "") ?: ""
        val c = URL("http://127.0.0.1:${EngineService.ENGINE_PORT}/settings")
            .openConnection() as HttpURLConnection
        try {
            c.setRequestProperty("Authorization", "Bearer $token")
            c.connectTimeout = 2000
            c.readTimeout = 3000
            val json = JSONObject(c.inputStream.bufferedReader().readText())
            val theme = json.optString("theme", "dark")
            val lang = if (json.optString("language", "en") == "id") "id" else "en"
            prefs.edit().putString("theme", theme).putString("language", lang).apply()
            when (theme) {
                "light" -> BG_LIGHT
                "amoled" -> BG_AMOLED
                else -> BG_DARK
            }
        } finally {
            c.disconnect()
        }
    } catch (_: Throwable) {
        BG_DARK
    }

    override fun onPause() {
        super.onPause()
        if (::webView.isInitialized) webView.onPause()
    }

    override fun onDestroy() {
        EngineService.unregisterHostActivity(this)
        super.onDestroy()
    }

    override fun onResume() {
        super.onResume()
        if (::webView.isInitialized) webView.onResume()
    }

    /** A link shared while the engine is still starting lives only in a field,
     *  so a rotation or a low-memory kill dropped it and the user's share went
     *  nowhere. Found in the UI/Android review. */
    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        pendingSharedUrl?.let { outState.putString(STATE_SHARED_URL, it) }
    }

    /**
     * A second share while the app already runs arrives here (the activity is
     * singleTask: sharing brings the existing window forward instead of
     * starting a second engine).
     */
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        val shared = sharedUrlFrom(intent) ?: return
        pendingSharedUrl = shared
        deliverSharedUrl()
    }

    /**
     * Hand a shared link to the UI, which prefills the URL box and probes it —
     * the user still picks the format, exactly as with a pasted link. Waits
     * for the page: giving the URL to a WebView that has no page would drop
     * it on the floor.
     */
    private fun deliverSharedUrl() {
        val url = pendingSharedUrl ?: return
        if (!pageLoaded) return
        pendingSharedUrl = null
        // a real event worth a line in the log: "why didn't my share arrive?"
        // — the host only, because this log lives in Android/media, which any
        // file manager can read (a private or tokenised link must not sit
        // there in the clear — v0.21.1 audit)
        val host = try {
            Uri.parse(url).host ?: "link"
        } catch (_: Throwable) {
            "link"
        }
        LogStore.write(this, "share.log", "shared link from: $host")
        // The full link stays useful for "why didn't my share arrive?" — but
        // the media-dir copy of every log is world-readable, so the URL goes to
        // the app-private dir only (v0.21.1 audit). Appended through the
        // bounded writer: one line per share used to grow this file for ever.
        LogStore.appendBounded(
            File(getExternalFilesDir(null) ?: filesDir, "logs/share-detail.log"),
            "shared link: $url\n")
        runOnUiThread {
            webView.evaluateJavascript(
                "window.suravidlShared && window.suravidlShared(${JSONObject.quote(url)})",
                null)
        }
    }

    /** JS bridge: window.AndroidHost.{quit,openBatterySettings,pickCookiesFile,openUrl,
     *  openFile,shareFile,cookiesStatus,deleteCookies,deleteMediaCopies,deleteMediaNamed,deleteMediaForJob,
     *  galleryExport,canInstallPackages,openInstallPermissionSettings,installApk}. */
    inner class HostBridge {
        /**
         * The wallpaper's Material You palette (Android 12+), as the tonal
         * steps the web UI maps onto its own tokens (v0.48.0). "" everywhere
         * else — the page hides its "Wallpaper" scheme when it gets no palette,
         * and desktop never calls this at all.
         *
         * `system_*_N` are the Material 3 tonal palettes the system derives from
         * the wallpaper; using fixed steps (not the raw accent) is what keeps
         * text legible on every wallpaper.
         */
        @JavascriptInterface
        fun dynamicPalette(): String {
            if (Build.VERSION.SDK_INT < 31) return ""
            fun hex(id: Int): String {
                val c = resources.getColor(id, theme)
                return String.format(Locale.US, "#%06X", 0xFFFFFF and c)
            }
            fun rgba(id: Int, alpha: Float): String {
                val c = resources.getColor(id, theme)
                return String.format(Locale.US, "rgba(%d,%d,%d,%.2f)",
                    (c shr 16) and 0xFF, (c shr 8) and 0xFF, c and 0xFF, alpha)
            }
            fun palette(bg: Int, panel: Int, text: Int, muted: Int,
                        accent: Int, accent2: Int, ink: Int, fg: Int,
                        lamp: String): String {
                return "{" +
                    "\"bg\":\"" + hex(bg) + "\"," +
                    "\"panel\":\"" + hex(panel) + "\"," +
                    "\"text\":\"" + hex(text) + "\"," +
                    "\"muted\":\"" + hex(muted) + "\"," +
                    "\"accent\":\"" + hex(accent) + "\"," +
                    "\"accent2\":\"" + hex(accent2) + "\"," +
                    "\"accent-fg\":\"" + hex(fg) + "\"," +
                    "\"accent-ink\":\"" + hex(ink) + "\"," +
                    "\"accent-soft\":\"" + rgba(accent, 0.14f) + "\"," +
                    "\"accent-line\":\"" + rgba(accent, 0.45f) + "\"," +
                    "\"glow\":\"" + rgba(accent, 0.40f) + "\"," +
                    "\"sel\":\"" + rgba(accent, 0.28f) + "\"," +
                    "\"lamp\":\"" + lamp + "\"}"   // v0.48.1: the quote before } was missing — JSON.parse threw
            }
            return try {
                val light = palette(
                    android.R.color.system_neutral1_50, android.R.color.system_neutral1_10,
                    android.R.color.system_neutral1_900, android.R.color.system_neutral2_700,
                    android.R.color.system_accent1_600, android.R.color.system_accent1_700,
                    android.R.color.system_accent1_700, android.R.color.system_neutral1_10,
                    rgba(android.R.color.system_accent1_600, 0.07f))
                val dark = palette(
                    android.R.color.system_neutral1_900, android.R.color.system_neutral1_800,
                    android.R.color.system_neutral1_100, android.R.color.system_neutral2_200,
                    android.R.color.system_accent1_200, android.R.color.system_accent1_100,
                    android.R.color.system_accent1_200, android.R.color.system_accent1_800,
                    rgba(android.R.color.system_accent1_200, 0.09f))
                "{\"light\":$light,\"dark\":$dark}"
            } catch (t: Throwable) {
                Log.w(SuravidlApp.TAG, "no wallpaper palette from this device", t)
                ""
            }
        }

        /**
         * Does a finished download also get a Gallery/Music copy?
         *
         * Below API 29 there is no scoped storage, so the app's own folder is
         * already reachable by file managers and `MediaImporter` skips the
         * import (it returns null). The UI must not promise a copy that was
         * never made — it asks this instead of guessing from a user agent.
         */
        @JavascriptInterface
        fun galleryExport(): Boolean = Build.VERSION.SDK_INT >= 29

        @JavascriptInterface
        fun quit() {
            runOnUiThread { quitCompletely() }
        }

        @JavascriptInterface
        fun openBatterySettings() {
            runOnUiThread { openBatterySettingsScreen() }
        }

        @JavascriptInterface
        fun pickCookiesFile() {
            runOnUiThread { openCookiePicker() }
        }

        /** Open a link (e.g. a release page) in the real browser: the in-app
         *  WebView has no tabs and target=_blank goes nowhere. */
        @JavascriptInterface
        fun openUrl(url: String) {
            if (!url.startsWith("https://")) return
            runOnUiThread {
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                } catch (_: Throwable) {
                }
            }
        }

        /**
         * Open the in-app browser on a page, so its streams can be sniffed.
         *
         * The entry point for "this site has no extractor but it does have a
         * player" (v0.24.1, M2 of the capture plan). An empty address is fine:
         * the browser shows its own "type an address" start page.
         */
        @JavascriptInterface
        fun openBrowser(url: String?) {
            val target = url?.trim().orEmpty()
            if (target.isNotEmpty() && !target.startsWith("http://") &&
                !target.startsWith("https://")) return
            runOnUiThread {
                try {
                    // CLEAR_TOP | SINGLE_TOP is not decoration: an identical
                    // singleTask launch is treated as a no-op on some Android
                    // versions — API 30 was one, with the same code passing on
                    // API 36 — so a second "open this in the browser" never
                    // reached the activity and the user kept scanning the
                    // previous page. With CLEAR_TOP the existing instance is
                    // brought forward and the new Intent is delivered to it
                    // (BrowserActivity.onNewIntent does the rest).
                    startActivity(Intent(this@MainActivity, BrowserActivity::class.java)
                        .putExtra(BrowserActivity.EXTRA_URL, target)
                        .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or
                                  Intent.FLAG_ACTIVITY_SINGLE_TOP))
                } catch (t: Throwable) {
                    LogStore.write(this@MainActivity, "browser-open.log",
                                   "browser failed to open: ${t.message}")
                    toast("could not open the browser")
                }
            }
        }

        /** Play a finished download: Android/data is invisible to file
         *  managers, but a provider grant lets the video player read it. */
        @JavascriptInterface
        fun openFile(path: String) {
            runOnUiThread { handOffFile(path, share = false) }
        }

        @JavascriptInterface
        fun shareFile(path: String) {
            runOnUiThread { handOffFile(path, share = true) }
        }

        @JavascriptInterface
        fun cookiesStatus(): String = CookieVault.status(this@MainActivity)

        @JavascriptInterface
        fun deleteCookies() {
            CookieVault.delete(this@MainActivity)
        }

        /** Gallery/Music copies of finished downloads (Settings → storage wipe). */
        @JavascriptInterface
        fun deleteMediaCopies(): Int =
            MediaLibrary.deleteOwnCopies(this@MainActivity)

        /** The trash button on one row: only that download's library copy. */
        @JavascriptInterface
        fun deleteMediaNamed(name: String?): Int =
            MediaLibrary.deleteOwnCopiesNamed(this@MainActivity, name)

        /** Trash one row's gallery copies by the job that made them — exact,
         *  so a same-named twin (or its " (2)" sibling) survives (v0.47.18). */
        @JavascriptInterface
        fun deleteMediaForJob(jobId: String?): Int =
            MediaLibrary.deleteOwnCopiesForJob(this@MainActivity, jobId)

        /**
         * Can this app request package installations?
         *
         * Below API 26 there was no per-app "install unknown apps" toggle (it
         * was a system-wide setting), so installs can always be dispatched.
         */
        @JavascriptInterface
        fun canInstallPackages(): Boolean {
            if (Build.VERSION.SDK_INT < 26) return true
            val canRequest = try {
                packageManager.canRequestPackageInstalls()
            } catch (_: Throwable) {
                false
            }
            // the decision itself lives in the pure, JVM-tested policy
            return !UpdateInstallPolicy.needsUnknownSourcesPrompt(
                Build.VERSION.SDK_INT, canRequest)
        }

        /**
         * Direct the user to the "Install unknown apps" settings screen for
         * suravidl so they can allow updates.
         */
        @JavascriptInterface
        fun openInstallPermissionSettings() {
            runOnUiThread {
                try {
                    val intent = if (Build.VERSION.SDK_INT >= 26) {
                        Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                               Uri.parse("package:$packageName"))
                    } else {
                        Intent(Settings.ACTION_SECURITY_SETTINGS)
                    }
                    startActivity(intent)
                } catch (t: Throwable) {
                    LogStore.write(this@MainActivity, "install-permission.log",
                                   "could not open install settings: ${t.message}")
                    toast("could not open install settings")
                }
            }
        }

        /**
         * Launch the system package installer for an APK downloaded by the
         * engine into cache/updates.
         */
        @JavascriptInterface
        fun installApk(fileName: String) {
            runOnUiThread {
                if (!UpdateInstallPolicy.safeName(fileName)) {
                    LogStore.write(this@MainActivity, "update-install.log",
                                   "rejected unsafe apk name: $fileName")
                    toast("invalid update file name")
                    return@runOnUiThread
                }
                val apk = File(cacheDir, "updates/$fileName")
                if (!apk.exists()) {
                    LogStore.write(this@MainActivity, "update-install.log",
                                   "update file missing: ${apk.absolutePath}")
                    toast("the update file is gone — download it again")
                    return@runOnUiThread
                }
                // v0.47.14 "the seal": the sha256 in version.json protects the
                // download, not the channel. Only an APK carrying THIS app's
                // signing certificate (and package name) may reach the
                // installer — a hijacked release feed cannot swap in a
                // foreign app, and Play Protect sees a check, not a dropper.
                if (ApkTrust.packageOf(this@MainActivity, apk) != packageName ||
                    !ApkTrust.signedLikeSelf(this@MainActivity, apk)) {
                    LogStore.write(this@MainActivity, "update-install.log",
                                   "refused ${apk.name}: not signed by this app's key")
                    toast("this update is not signed by the same key — refusing")
                    return@runOnUiThread
                }
                try {
                    val uri = FileProvider.getUriForFile(
                        this@MainActivity, "$packageName.fileprovider", apk)
                    val intent = Intent(Intent.ACTION_VIEW).apply {
                        setDataAndType(uri, "application/vnd.android.package-archive")
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                    startActivity(intent)
                } catch (t: Throwable) {
                    LogStore.write(this@MainActivity, "update-install.log",
                                   "installer launch failed: ${t.message}")
                    toast("could not open the package installer")
                }
            }
        }
    }

    private fun toast(msg: String) {
        Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
    }

    /** Where downloads may live: the engine's folder and the legacy internal one. */
    private fun downloadRoots(): List<File> = listOf(
        File(getExternalFilesDir(android.os.Environment.DIRECTORY_MOVIES) ?: filesDir, "suravidl"),
        File(filesDir, "suravidl"),
    )

    /** Hand a file to another app (player / share sheet) via our FileProvider. */
    private fun handOffFile(path: String, share: Boolean) {
        val f = File(path)
        if (f.isDirectory) {
            // A playlist row reports the download folder: there is no single
            // file to hand to another app (v0.21.2 audit).
            toast("this row is a folder — open a file's own row instead")
            return
        }
        if (!f.exists()) {
            toast("file is gone")
            return
        }
        // FileProvider's scope also covers cache/updates (the downloaded
        // APK), so the path alone is not permission to hand a file out:
        // only the download folders may leave the app (v0.47.14, audit V-06)
        if (!PathGuard.insideAny(f, downloadRoots())) {
            toast("that file is outside the downloads folder")
            return
        }
        val mime = when (f.extension.lowercase()) {
            "mp4", "webm", "mkv", "mov", "3gp" -> "video/*"
            "m4a", "mp3", "opus", "ogg", "wav", "aac", "flac" -> "audio/*"
            "srt", "vtt" -> "text/plain"
            else -> "*/*"
        }
        try {
            val uri = FileProvider.getUriForFile(
                this, "$packageName.fileprovider", f)
            val intent = if (share) {
                Intent(Intent.ACTION_SEND).apply {
                    type = mime
                    putExtra(Intent.EXTRA_STREAM, uri)
                    // The platform migrates EXTRA_STREAM into clipData on the
                    // way out, so the read grant normally survives anyway —
                    // this states it instead of trusting that, because a
                    // chooser entry that loses the grant surfaces to the user
                    // as "suravidl crashed" (UI/Android review).
                    clipData = ClipData.newRawUri(null, uri)
                }
            } else {
                Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(uri, mime)
                }
            }
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            startActivity(
                if (share) Intent.createChooser(intent, "Share") else intent)
        } catch (e: Throwable) {
            LogStore.write(this, "open-file.log", "open failed: ${e.message}")
            toast("no app can open this file")
        }
    }

    /** SAF picker: copy the chosen cookies.txt into the app dir, hand the path to the UI. */
    private fun openCookiePicker() {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "*/*"
        }
        try {
            startActivityForResult(intent, REQUEST_COOKIES)
        } catch (_: Throwable) {
            notifyCookiesPicked(null)
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQUEST_COOKIES) return
        val uri = data?.data
        if (resultCode != Activity.RESULT_OK || uri == null) {
            notifyCookiesPicked(null)
            return
        }
        try {
            val bytes = contentResolver.openInputStream(uri)!!.use { it.readBytes() }
            CookieVault.save(this, bytes)          // encrypted; plaintext dropped
            val session = CookieVault.unlockForSession(this)
            notifyCookiesPicked(session?.absolutePath)
        } catch (e: Throwable) {
            LogStore.write(this@MainActivity, "cookies-import.log",
                           "cookie import failed: ${e.message}")
            notifyCookiesPicked(null)
        }
    }

    /** Point the engine at the decrypted session copy (stable path, recreated
     *  on every start); with nothing stored, clear any stale setting. */
    private fun restoreCookieSession() {
        CookieVault.lockSession(this)               // stale copy from a crash
        CookieVault.migrateLegacy(this)             // encrypt pre-vault imports
        val f = CookieVault.unlockForSession(this)
        pushCookiesSetting(if (f != null) f.absolutePath else "")
    }

    private fun pushCookiesSetting(path: String) {
        try {
            val token = getSharedPreferences("engine", MODE_PRIVATE)
                .getString("token", "") ?: ""
            val c = URL("http://127.0.0.1:${EngineService.ENGINE_PORT}/settings")
                .openConnection() as HttpURLConnection
            c.requestMethod = "POST"
            c.setRequestProperty("Authorization", "Bearer $token")
            c.setRequestProperty("Content-Type", "application/json")
            c.connectTimeout = 3000
            c.readTimeout = 3000
            c.doOutput = true
            val body = JSONObject().put("cookies_file", path).toString()
            c.outputStream.use { it.write(body.toByteArray()) }
            c.responseCode
        } catch (e: Throwable) {
            LogStore.write(this, "cookies-session.log",
                           "cookie session: ${e.message}")
        }
    }

    private fun notifyCookiesPicked(path: String?) {
        val arg = if (path == null) "null" else JSONObject.quote(path)
        runOnUiThread {
            webView.evaluateJavascript(
                "window.onCookiesPicked && window.onCookiesPicked($arg)", null)
        }
    }

    /** Full shutdown: stop the engine service, remove the task, free the RAM. */
    private fun quitCompletely() {
        CookieVault.lockSession(this)               // no readable copy at rest
        try {
            stopService(Intent(this, EngineService::class.java))
        } catch (_: Throwable) {
        }
        finishAndRemoveTask()
        Process.killProcess(Process.myPid())
    }

    private fun openBatterySettingsScreen() {
        val candidates = listOf(
            Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS),
            Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                   Uri.parse("package:$packageName")),
        )
        for (intent in candidates) {
            try {
                startActivity(intent)
                return
            } catch (_: Throwable) {
            }
        }
    }

    companion object {
        const val BG_DARK = 0xFF0F1216.toInt()
        const val BG_LIGHT = 0xFFE7E4DE.toInt()
        const val BG_AMOLED = 0xFF000000.toInt()
        private const val REQUEST_COOKIES = 4101
        private const val PREF_NOTIF_PROMPTED = "notif_prompted"

        /** Where a not-yet-delivered shared link waits out a config change. */
        private const val STATE_SHARED_URL = "pending_shared_url"

        /** "https://…" / "http://…", the leading scheme is optional. */
        private val URL_RE = Regex("""https?://[^\s<>"']+""", RegexOption.IGNORE_CASE)

        /** A bare host with a TLD, e.g. youtu.be/x or www.example.com/a?b=c —
         *  the trailing label may carry digits so "clip.mp4" is matched WHOLE
         *  and can then be rejected as a file name rather than a host. */
        private val BARE_HOST_RE = Regex(
            """(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z](?:[a-z0-9-]*[a-z0-9])?(?::\d+)?(?:/[^\s<>"']*)?""",
            RegexOption.IGNORE_CASE)

        /** Trailing punctuation that belongs to the sentence, not the URL. */
        private const val TRAILING = ".,;:!?)]}\u00bb\"'"

        /** How much of a share we look at: a link is short, and the bare-host
         *  pattern is quadratic on long text (v0.21.1 audit — ANR fix). */
        private const val SHARE_MAX = 4096

        /** File extensions that look like a TLD but are not one ("clip.mp4"). */
        private val FILE_EXT = setOf(
            "mp4", "mp3", "m4a", "m4v", "webm", "mkv", "mov", "avi", "pdf", "jpg",
            "jpeg", "png", "gif", "webp", "txt", "zip", "rar", "apk", "csv",
        )

        /**
         * The link inside a text shared from another app, or null.
         *
         * Shares arrive wrapped: "Title – https://…", "Try this https://… !",
         * sometimes just "youtu.be/xyz". Pure on purpose, so a test can point
         * every shape at it without an engine or a UI.
         */
        fun sharedUrlFrom(intent: Intent?): String? {
            if (intent == null || intent.action != Intent.ACTION_SEND) return null
            val text = intent.getStringExtra(Intent.EXTRA_TEXT)?.trim().orEmpty()
            // a share is handled once: the framework replays the intent on every
            // recreation (rotation, dark mode, "don't keep activities") and
            // would otherwise re-fill the URL box behind the user's back
            // (v0.21.1 audit)
            intent.removeExtra(Intent.EXTRA_TEXT)
            if (text.isEmpty()) return null
            return firstUrlIn(text)
        }

        fun firstUrlIn(text: String): String? {
            // A share can carry up to a megabyte (Binder's limit) and the
            // bare-host pattern backtracks quadratically on text without dots:
            // one such share blocked the UI thread for minutes (an ANR, on
            // launch and on every recreation). Bound the input first — a link
            // is nowhere near this long (v0.21.1 audit).
            val bounded = if (text.length > SHARE_MAX) text.take(SHARE_MAX) else text
            URL_RE.find(bounded)?.let { return clean(it.value) }
            // No scheme: accept a bare host, but only a plausible one — not a
            // word inside an e-mail address or a file name.
            for (match in BARE_HOST_RE.findAll(bounded)) {
                val before = bounded.getOrNull(match.range.first - 1)
                if (before != null &&
                    (before == '@' || before.isLetterOrDigit() || before == '-' ||
                     before == '.')) continue
                val candidate = clean(match.value)
                val host = candidate.substringBefore('/').substringBefore(':')
                val tld = host.substringAfterLast('.').lowercase()
                if (!host.contains('.') || host.startsWith('.') || host.endsWith('.')) continue
                if (tld in FILE_EXT) continue
                return "https://$candidate"
            }
            return null
        }

        private fun clean(raw: String): String =
            raw.trimEnd { it in TRAILING }
    }
}
