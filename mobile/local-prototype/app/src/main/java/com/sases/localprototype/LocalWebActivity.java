package com.sases.localprototype;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Bitmap;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.webkit.ConsoleMessage;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

public class LocalWebActivity extends Activity {
    private static final String TAG = "SASES_LOCAL_WEB";
    private static final String BOOT_URL = "http://127.0.0.1:8765/local_app.html";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Log.i(TAG, "WEBVIEW_ACTIVITY_CREATED");
        WebView webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(true);
        WebView.setWebContentsDebuggingEnabled(true);
        webView.addJavascriptInterface(new NativeBridge(), "SASESNative");
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onConsoleMessage(ConsoleMessage message) {
                Log.i(TAG, "CONSOLE " + message.message() + " @ " + message.lineNumber());
                return true;
            }
        });
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView view, String url) {
                Log.i(TAG, "PAGE_FINISHED " + url);
                view.evaluateJavascript(
                        "document.title + ' | ' + (document.body ? document.body.innerText.slice(0,300) : '')",
                        value -> Log.i(TAG, "PAGE_TEXT " + value));
                new Handler(Looper.getMainLooper()).postDelayed(() -> view.evaluateJavascript(
                        "document.querySelector('#status')?.innerText + ' | ' + (document.body ? document.body.innerText.slice(0,400) : '')",
                        value -> Log.i(TAG, "PAGE_TEXT_LATE " + value)), 3000);

            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                Log.i(TAG, "PAGE_STARTED " + url);
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                Log.e(TAG, "WEB_ERROR " + request.getUrl() + " " + error.getDescription());
            }
        });
        setContentView(webView);
        webView.loadUrl(BOOT_URL);
    }

    public class NativeBridge {
        @JavascriptInterface
        public void shareText(String text) {
            final String value = text == null ? "" : text;
            runOnUiThread(() -> {
                Intent send = new Intent(Intent.ACTION_SEND);
                send.setType("text/plain");
                send.putExtra(Intent.EXTRA_TEXT, value);
                Intent chooser = Intent.createChooser(send, "分享 SASES");
                chooser.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(chooser);
            });
        }
    }
}
