package top.badhope.bigrobot;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.view.Window;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.SslErrorHandler;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

public class MainActivity extends Activity {
    private static final String PREFS = "bigrobot_console";
    private static final String KEY_SERVER = "server_url";
    private static final String VERSION = "1.0.0";

    private SharedPreferences prefs;
    private WebView webView;
    private LinearLayout setupView;
    private LinearLayout offlineView;
    private EditText urlInput;
    private TextView setupStatus;
    private Button connectBtn;
    private Button testBtn;
    private Button settingsBtn;
    private Button retryBtn;
    private Button changeServerBtn;

    private String serverUrl = "";
    private String serverHost = "";
    private final Handler mainHandler = new Handler(Looper.getMainLooper());

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        serverUrl = normalizeUrl(prefs.getString(KEY_SERVER, ""));
        serverHost = hostOf(serverUrl);

        Window window = getWindow();
        window.setStatusBarColor(Color.parseColor("#14171B"));
        window.setNavigationBarColor(Color.parseColor("#F2F0EA"));
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.O) {
            int flags = window.getDecorView().getSystemUiVisibility();
            flags &= ~View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
            flags |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            window.getDecorView().setSystemUiVisibility(flags);
        }

        setContentView(R.layout.activity_main);
        webView = findViewById(R.id.webview);
        setupView = findViewById(R.id.setupView);
        offlineView = findViewById(R.id.offlineView);
        urlInput = findViewById(R.id.urlInput);
        setupStatus = findViewById(R.id.setupStatus);
        connectBtn = findViewById(R.id.connectBtn);
        testBtn = findViewById(R.id.testBtn);
        settingsBtn = findViewById(R.id.settingsBtn);
        retryBtn = findViewById(R.id.retryBtn);
        changeServerBtn = findViewById(R.id.changeServerBtn);

        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setMediaPlaybackRequiresUserGesture(true);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setDisplayZoomControls(false);
        s.setTextZoom(100);
        s.setUserAgentString(s.getUserAgentString() + " BigRobotAndroid/" + VERSION);

        CookieManager cookies = CookieManager.getInstance();
        cookies.setAcceptCookie(true);
        cookies.setAcceptThirdPartyCookies(webView, false);

        webView.setBackgroundColor(Color.parseColor("#F2F0EA"));
        WebView.setWebContentsDebuggingEnabled(false);

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return handleUrl(request.getUrl());
            }

            @Override
            @SuppressWarnings("deprecation")
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                return handleUrl(Uri.parse(url));
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                if (!isSetupVisible()) offlineView.setVisibility(View.GONE);
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame() && !isSetupVisible()) {
                    offlineView.setVisibility(View.VISIBLE);
                }
            }

            @Override
            public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
                handler.cancel();
                if (!isSetupVisible()) offlineView.setVisibility(View.VISIBLE);
            }
        });

        webView.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String userAgent, String contentDisposition,
                                        String mimetype, long contentLength) {
                openExternal(Uri.parse(url));
            }
        });

        connectBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                connectFromInput();
            }
        });
        testBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                testFromInput();
            }
        });
        settingsBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showSetup();
            }
        });
        retryBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                if (serverUrl.isEmpty()) {
                    showSetup();
                } else {
                    offlineView.setVisibility(View.GONE);
                    webView.loadUrl(serverUrl + "/");
                }
            }
        });
        changeServerBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showSetup();
            }
        });

        if (savedInstanceState != null) {
            String restored = webView.restoreState(savedInstanceState) == null ? "" : webView.getUrl();
            if (!serverUrl.isEmpty() && restored != null && !restored.isEmpty()) {
                setupView.setVisibility(View.GONE);
                offlineView.setVisibility(View.GONE);
                return;
            }
        }
        if (serverUrl.isEmpty()) {
            showSetup();
        } else {
            setupView.setVisibility(View.GONE);
            offlineView.setVisibility(View.GONE);
            webView.loadUrl(serverUrl + "/");
        }
    }

    private boolean isSetupVisible() {
        return setupView.getVisibility() == View.VISIBLE;
    }

    private void showSetup() {
        offlineView.setVisibility(View.GONE);
        setupView.setVisibility(View.VISIBLE);
        urlInput.setText(serverUrl.isEmpty() ? "http://192.168.1.10:5300" : serverUrl);
        urlInput.setSelection(urlInput.getText().length());
        setupStatus.setText("");
        urlInput.requestFocus();
    }

    private void connectFromInput() {
        String normalized = normalizeUrl(urlInput.getText().toString());
        if (normalized.isEmpty()) {
            setupStatus.setTextColor(Color.parseColor("#B23B22"));
            setupStatus.setText(R.string.url_invalid);
            return;
        }
        serverUrl = normalized;
        serverHost = hostOf(serverUrl);
        prefs.edit().putString(KEY_SERVER, serverUrl).apply();
        setupView.setVisibility(View.GONE);
        offlineView.setVisibility(View.GONE);
        webView.loadUrl(serverUrl + "/");
    }

    private void testFromInput() {
        final String normalized = normalizeUrl(urlInput.getText().toString());
        if (normalized.isEmpty()) {
            setupStatus.setTextColor(Color.parseColor("#B23B22"));
            setupStatus.setText(R.string.url_invalid);
            return;
        }
        setupStatus.setTextColor(Color.parseColor("#736F66"));
        setupStatus.setText(R.string.testing);
        testBtn.setEnabled(false);
        connectBtn.setEnabled(false);
        final long started = System.currentTimeMillis();
        new Thread(new Runnable() {
            @Override
            public void run() {
                boolean okValue = false;
                String resultValue;
                HttpURLConnection conn = null;
                try {
                    URL u = new URL(normalized + "/healthz");
                    conn = (HttpURLConnection) u.openConnection();
                    conn.setConnectTimeout(5000);
                    conn.setReadTimeout(5000);
                    conn.setRequestMethod("GET");
                    conn.setRequestProperty("Accept", "application/json,text/plain,*/*");
                    int code = conn.getResponseCode();
                    StringBuilder body = new StringBuilder();
                    InputStream in = code >= 400 ? conn.getErrorStream() : conn.getInputStream();
                    if (in != null) {
                        byte[] buf = new byte[1024];
                        int n;
                        while ((n = in.read(buf)) > 0 && body.length() < 2048) {
                            body.append(new String(buf, 0, n, StandardCharsets.UTF_8));
                        }
                        in.close();
                    }
                    boolean bigrobot = body.indexOf("\"code\"") >= 0 && body.indexOf("0") >= 0;
                    long ms = System.currentTimeMillis() - started;
                    if (code >= 200 && code < 400) {
                        okValue = true;
                        resultValue = getString(bigrobot ? R.string.testing_ok : R.string.testing_ok_warn)
                                + "（" + ms + " ms）";
                    } else {
                        resultValue = getString(R.string.testing_fail) + "HTTP " + code;
                    }
                } catch (Exception e) {
                    resultValue = getString(R.string.testing_fail) + e.getClass().getSimpleName();
                } finally {
                    if (conn != null) conn.disconnect();
                }
                final String result = resultValue;
                final boolean ok = okValue;
                mainHandler.post(new Runnable() {
                    @Override
                    public void run() {
                        testBtn.setEnabled(true);
                        connectBtn.setEnabled(true);
                        setupStatus.setTextColor(Color.parseColor(ok ? "#1E7C68" : "#B23B22"));
                        setupStatus.setText(result);
                    }
                });
            }
        }).start();
    }

    private boolean handleUrl(Uri uri) {
        if (uri == null) return false;
        String scheme = uri.getScheme();
        if ("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme)) {
            String host = uri.getHost();
            if (serverHost != null && serverHost.equalsIgnoreCase(host)) {
                return false;
            }
            openExternal(uri);
            return true;
        }
        if ("about".equalsIgnoreCase(scheme) || "javascript".equalsIgnoreCase(scheme)) {
            return false;
        }
        openExternal(uri);
        return true;
    }

    private static String normalizeUrl(String raw) {
        String value = raw == null ? "" : raw.trim();
        if (value.isEmpty()) return "";
        if (!value.matches("^[a-zA-Z][a-zA-Z0-9+.-]*://.*")) value = "http://" + value;
        Uri uri;
        try {
            uri = Uri.parse(value);
        } catch (Exception e) {
            return "";
        }
        String scheme = uri.getScheme();
        String authority = uri.getEncodedAuthority();
        if (scheme == null) return "";
        if (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme)) return "";
        if (authority == null || authority.isEmpty() || authority.contains("@")) return "";
        String host = uri.getHost();
        if (host == null || host.isEmpty()) return "";
        String path = uri.getEncodedPath();
        if (path == null) path = "";
        while (path.endsWith("/")) path = path.substring(0, path.length() - 1);
        return scheme.toLowerCase() + "://" + authority + path;
    }

    private static String hostOf(String url) {
        if (url == null || url.isEmpty()) return "";
        Uri uri = Uri.parse(url);
        String host = uri.getHost();
        return host == null ? "" : host;
    }

    private void openExternal(Uri uri) {
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, uri);
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(intent);
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, R.string.external_missing, Toast.LENGTH_SHORT).show();
        } catch (Exception e) {
            Toast.makeText(this, R.string.external_missing, Toast.LENGTH_SHORT).show();
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        if (webView != null) webView.saveState(outState);
    }

    @Override
    public void onBackPressed() {
        if (offlineView.getVisibility() == View.VISIBLE) {
            showSetup();
            return;
        }
        if (isSetupVisible()) {
            if (webView.getUrl() != null && !webView.getUrl().isEmpty()) {
                setupView.setVisibility(View.GONE);
                return;
            }
            super.onBackPressed();
            return;
        }
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();
    }

    @Override
    protected void onDestroy() {
        if (webView != null) {
            webView.setWebViewClient(null);
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }
}
