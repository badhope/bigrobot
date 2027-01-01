package top.badhope.bigrobot;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentValues;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.text.InputType;
import android.util.Base64;
import android.view.MenuItem;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.JsPromptResult;
import android.webkit.JsResult;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.SslErrorHandler;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebStorage;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.PopupMenu;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.ConnectException;
import java.net.HttpURLConnection;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.net.UnknownHostException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import javax.net.ssl.SSLException;

public class MainActivity extends Activity {
    private static final String PREFS = "bigrobot_console";
    private static final String KEY_SERVER = "server_url";
    private static final String KEY_RECENT = "recent_servers";
    private static final int MAX_RECENT = 5;
    private static final int REQUEST_FILE_CHOOSER = 1001;
    private static final int REQUEST_WRITE_PERMISSION = 1002;

    private SharedPreferences prefs;
    private WebView webView;
    private View setupView;
    private LinearLayout offlineView;
    private HorizontalScrollView recentScroll;
    private LinearLayout recentRow;
    private EditText urlInput;
    private TextView setupStatus;
    private TextView offlineDetail;
    private TextView refreshBtn;
    private TextView settingsBtn;
    private TextView clearSessionBtn;
    private TextView moreBtn;
    private Button connectBtn;
    private Button testBtn;
    private Button retryBtn;
    private Button changeServerBtn;
    private ProgressBar loadProgress;

    private String serverUrl = "";
    private String appVersion = "";
    private String pendingDownloadUrl = "";
    private String pendingDownloadUserAgent = "";
    private String pendingDownloadFilename = "";
    private String pendingDownloadMime = "";
    // 每次 blob 导出生成的一次性令牌：只有主进程注入的下载脚本能拿到，阻断同页第三方 iframe 直接调用 JS 桥。
    private volatile String pendingBridgeToken = "";
    private ValueCallback<Uri[]> filePathCallback;
    private ConnectivityManager connectivityManager;
    private ConnectivityManager.NetworkCallback networkCallback;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        serverUrl = ShellUtils.normalizeUrl(prefs.getString(KEY_SERVER, ""));
        appVersion = resolveAppVersion();

        Window window = getWindow();
        window.setStatusBarColor(Color.parseColor("#14171B"));
        window.setNavigationBarColor(Color.parseColor("#F2F0EA"));
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            int flags = window.getDecorView().getSystemUiVisibility();
            flags &= ~View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
            flags |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            window.getDecorView().setSystemUiVisibility(flags);
        }

        setContentView(R.layout.activity_main);
        webView = findViewById(R.id.webview);
        setupView = findViewById(R.id.setupView);
        offlineView = findViewById(R.id.offlineView);
        recentScroll = findViewById(R.id.recentScroll);
        recentRow = findViewById(R.id.recentRow);
        urlInput = findViewById(R.id.urlInput);
        setupStatus = findViewById(R.id.setupStatus);
        offlineDetail = findViewById(R.id.offlineDetail);
        refreshBtn = findViewById(R.id.refreshBtn);
        settingsBtn = findViewById(R.id.settingsBtn);
        clearSessionBtn = findViewById(R.id.clearSessionBtn);
        moreBtn = findViewById(R.id.moreBtn);
        connectBtn = findViewById(R.id.connectBtn);
        testBtn = findViewById(R.id.testBtn);
        retryBtn = findViewById(R.id.retryBtn);
        changeServerBtn = findViewById(R.id.changeServerBtn);
        loadProgress = findViewById(R.id.loadProgress);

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
        s.setUserAgentString(s.getUserAgentString() + " BigRobotAndroid/" + appVersion);

        CookieManager cookies = CookieManager.getInstance();
        cookies.setAcceptCookie(true);
        cookies.setAcceptThirdPartyCookies(webView, false);

        webView.setBackgroundColor(Color.parseColor("#F2F0EA"));
        WebView.setWebContentsDebuggingEnabled(false);
        webView.addJavascriptInterface(new DownloadBridge(), "BigRobotAndroid");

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
                pendingBridgeToken = "";
                if (!isSetupVisible()) {
                    offlineView.setVisibility(View.GONE);
                    offlineDetail.setText(R.string.offline_detail_default);
                }
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (!isSetupVisible()) loadProgress.setVisibility(View.GONE);
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame() && !isSetupVisible()) {
                    String desc = error != null && error.getDescription() != null
                            ? error.getDescription().toString()
                            : (error != null ? String.valueOf(error.getErrorCode()) : "network error");
                    showOffline(getString(R.string.offline_detail_error, desc));
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse errorResponse) {
                if (request != null && request.isForMainFrame() && !isSetupVisible()
                        && errorResponse != null && errorResponse.getStatusCode() >= 500) {
                    showOffline(getString(R.string.offline_detail_http, errorResponse.getStatusCode()));
                }
            }

            @Override
            public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
                handler.cancel();
                if (!isSetupVisible()) showOffline(getString(R.string.offline_detail_ssl));
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                if (webView != null) {
                    ViewGroup parent = (ViewGroup) webView.getParent();
                    if (parent != null) parent.removeView(webView);
                    webView.destroy();
                    webView = null;
                }
                mainHandler.post(new Runnable() {
                    @Override
                    public void run() {
                        if (!isFinishing() && !isDestroyed()) recreate();
                    }
                });
                return true;
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int newProgress) {
                if (isSetupVisible()) {
                    loadProgress.setVisibility(View.GONE);
                    return;
                }
                loadProgress.setProgress(newProgress);
                loadProgress.setVisibility(newProgress >= 100 ? View.GONE : View.VISIBLE);
            }

            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                if (filePathCallback != null) {
                    filePathCallback.onReceiveValue(null);
                    filePathCallback = null;
                }
                filePathCallback = callback;
                Intent intent;
                try {
                    intent = params != null ? params.createIntent() : null;
                } catch (Exception e) {
                    intent = null;
                }
                if (intent == null) {
                    intent = new Intent(Intent.ACTION_GET_CONTENT);
                    intent.addCategory(Intent.CATEGORY_OPENABLE);
                    intent.setType("*/*");
                }
                if (params != null && params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) {
                    intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                }
                try {
                    startActivityForResult(Intent.createChooser(intent, getString(R.string.choose_file)), REQUEST_FILE_CHOOSER);
                } catch (ActivityNotFoundException e) {
                    filePathCallback = null;
                    callback.onReceiveValue(null);
                    Toast.makeText(MainActivity.this, R.string.external_missing, Toast.LENGTH_SHORT).show();
                    return false;
                }
                return true;
            }

            @Override
            public boolean onJsAlert(WebView view, String url, String message, final JsResult result) {
                if (isFinishing()) {
                    result.cancel();
                    return true;
                }
                AlertDialog.Builder builder = new AlertDialog.Builder(MainActivity.this)
                        .setTitle(R.string.app_name)
                        .setMessage(message)
                        .setPositiveButton(android.R.string.ok, new DialogInterface.OnClickListener() {
                            @Override
                            public void onClick(DialogInterface dialog, int which) {
                                result.confirm();
                            }
                        })
                        .setOnCancelListener(new DialogInterface.OnCancelListener() {
                            @Override
                            public void onCancel(DialogInterface dialog) {
                                result.cancel();
                            }
                        });
                builder.show();
                return true;
            }

            @Override
            public boolean onJsConfirm(WebView view, String url, String message, final JsResult result) {
                if (isFinishing()) {
                    result.cancel();
                    return true;
                }
                new AlertDialog.Builder(MainActivity.this)
                        .setTitle(R.string.app_name)
                        .setMessage(message)
                        .setPositiveButton(android.R.string.ok, new DialogInterface.OnClickListener() {
                            @Override
                            public void onClick(DialogInterface dialog, int which) {
                                result.confirm();
                            }
                        })
                        .setNegativeButton(android.R.string.cancel, new DialogInterface.OnClickListener() {
                            @Override
                            public void onClick(DialogInterface dialog, int which) {
                                result.cancel();
                            }
                        })
                        .setOnCancelListener(new DialogInterface.OnCancelListener() {
                            @Override
                            public void onCancel(DialogInterface dialog) {
                                result.cancel();
                            }
                        })
                        .show();
                return true;
            }

            @Override
            public boolean onJsPrompt(WebView view, String url, String message, String defaultValue,
                                      final JsPromptResult result) {
                if (isFinishing()) {
                    result.cancel();
                    return true;
                }
                final EditText input = new EditText(MainActivity.this);
                input.setInputType(InputType.TYPE_CLASS_TEXT);
                input.setText(defaultValue == null ? "" : defaultValue);
                input.setSelection(input.getText().length());
                input.setPadding(dp(20), dp(8), dp(20), dp(8));
                new AlertDialog.Builder(MainActivity.this)
                        .setTitle(message == null || message.isEmpty() ? getString(R.string.app_name) : message)
                        .setView(input)
                        .setPositiveButton(android.R.string.ok, new DialogInterface.OnClickListener() {
                            @Override
                            public void onClick(DialogInterface dialog, int which) {
                                result.confirm(input.getText().toString());
                            }
                        })
                        .setNegativeButton(android.R.string.cancel, new DialogInterface.OnClickListener() {
                            @Override
                            public void onClick(DialogInterface dialog, int which) {
                                result.cancel();
                            }
                        })
                        .setOnCancelListener(new DialogInterface.OnCancelListener() {
                            @Override
                            public void onCancel(DialogInterface dialog) {
                                result.cancel();
                            }
                        })
                        .show();
                return true;
            }
        });

        webView.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String userAgent, String contentDisposition,
                                        String mimetype, long contentLength) {
                handleDownload(url, userAgent, contentDisposition, mimetype);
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
        refreshBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                if (webView == null || isSetupVisible()) return;
                offlineView.setVisibility(View.GONE);
                if (serverUrl.isEmpty()) {
                    showSetup();
                } else {
                    String current = webView.getUrl();
                    if (current == null || current.isEmpty()) webView.loadUrl(serverUrl + "/");
                    else webView.reload();
                }
            }
        });
        retryBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                if (serverUrl.isEmpty() || webView == null) {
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
        clearSessionBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                confirmClearSession();
            }
        });
        moreBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showMoreMenu();
            }
        });

        registerNetworkCallback();

        if (savedInstanceState != null && webView != null) {
            try {
                if (webView.restoreState(savedInstanceState) != null
                        && webView.getUrl() != null && !webView.getUrl().isEmpty()) {
                    setupView.setVisibility(View.GONE);
                    offlineView.setVisibility(View.GONE);
                    return;
                }
            } catch (Exception ignored) {
                // 恢复失败则按正常流程重新加载
            }
        }
        if (serverUrl.isEmpty()) {
            showSetup();
        } else {
            loadConsole();
        }
    }

    private int dp(int value) {
        return Math.round(getResources().getDisplayMetrics().density * value);
    }

    private boolean isSetupVisible() {
        return setupView != null && setupView.getVisibility() == View.VISIBLE;
    }

    private void loadConsole() {
        setupView.setVisibility(View.GONE);
        offlineView.setVisibility(View.GONE);
        if (webView != null && !serverUrl.isEmpty()) webView.loadUrl(serverUrl + "/");
    }

    private void showOffline(String detail) {
        loadProgress.setVisibility(View.GONE);
        offlineDetail.setText(detail == null || detail.isEmpty() ? getString(R.string.offline_detail_default) : detail);
        offlineView.setVisibility(View.VISIBLE);
    }

    private void showSetup() {
        pendingBridgeToken = "";
        offlineView.setVisibility(View.GONE);
        loadProgress.setVisibility(View.GONE);
        setupView.setVisibility(View.VISIBLE);
        urlInput.setText(serverUrl.isEmpty() ? "http://192.168.1.10:5300" : serverUrl);
        urlInput.setSelection(urlInput.getText().length());
        setupStatus.setText("");
        renderRecent();
        urlInput.requestFocus();
    }

    private void connectFromInput() {
        final String normalized = ShellUtils.normalizeUrl(urlInput.getText().toString());
        if (normalized.isEmpty()) {
            setupStatus.setTextColor(Color.parseColor("#B23B22"));
            setupStatus.setText(R.string.url_invalid);
            return;
        }
        boolean changed = !normalized.equals(serverUrl);
        pendingBridgeToken = "";
        serverUrl = normalized;
        prefs.edit().putString(KEY_SERVER, serverUrl).apply();
        saveRecent(serverUrl);
        if (changed && webView != null) webView.clearHistory();
        loadConsole();
    }

    private void testFromInput() {
        final String normalized = ShellUtils.normalizeUrl(urlInput.getText().toString());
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
                    // 与桌面端探测一致：不自动跟随重定向，3xx 只按可访问状态提示。
                    conn.setInstanceFollowRedirects(false);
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
                    boolean bigrobot = ShellUtils.isHealthPayload(body.toString());
                    long ms = System.currentTimeMillis() - started;
                    if (code >= 200 && code < 400) {
                        okValue = true;
                        resultValue = getString(bigrobot ? R.string.testing_ok : R.string.testing_ok_warn)
                                + "（" + ms + " ms）";
                    } else {
                        resultValue = getString(R.string.testing_fail) + "HTTP " + code;
                    }
                } catch (UnknownHostException e) {
                    resultValue = getString(R.string.testing_fail_dns);
                } catch (ConnectException e) {
                    resultValue = getString(R.string.testing_fail_refused);
                } catch (SocketTimeoutException e) {
                    resultValue = getString(R.string.testing_fail_timeout);
                } catch (SSLException e) {
                    resultValue = getString(R.string.testing_fail_ssl);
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
                        if (isFinishing()) return;
                        testBtn.setEnabled(true);
                        connectBtn.setEnabled(true);
                        setupStatus.setTextColor(Color.parseColor(ok ? "#1E7C68" : "#B23B22"));
                        setupStatus.setText(result);
                    }
                });
            }
        }).start();
    }

    private List<String> loadRecent() {
        List<String> list = new ArrayList<>();
        try {
            JSONArray arr = new JSONArray(prefs.getString(KEY_RECENT, "[]"));
            for (int i = 0; i < arr.length() && list.size() < MAX_RECENT; i++) {
                String url = ShellUtils.normalizeUrl(arr.optString(i, ""));
                if (!url.isEmpty() && !list.contains(url)) list.add(url);
            }
        } catch (Exception ignored) {
            // 损坏时按空列表处理
        }
        if (list.isEmpty() && !serverUrl.isEmpty()) list.add(serverUrl);
        return list;
    }

    private void saveRecent(String url) {
        List<String> list = loadRecent();
        list.remove(url);
        list.add(0, url);
        while (list.size() > MAX_RECENT) list.remove(list.size() - 1);
        JSONArray arr = new JSONArray();
        for (int i = 0; i < list.size(); i++) arr.put(list.get(i));
        prefs.edit().putString(KEY_RECENT, arr.toString()).apply();
    }

    private void renderRecent() {
        recentRow.removeAllViews();
        List<String> items = loadRecent();
        if (items.isEmpty()) {
            recentScroll.setVisibility(View.GONE);
            return;
        }
        recentScroll.setVisibility(View.VISIBLE);
        for (int i = 0; i < items.size(); i++) {
            final String item = items.get(i);
            TextView chip = new TextView(this);
            chip.setText(item);
            chip.setTextSize(12);
            chip.setTextColor(Color.parseColor("#5F5A51"));
            chip.setSingleLine(true);
            chip.setPadding(dp(12), dp(6), dp(12), dp(6));
            GradientDrawable bg = new GradientDrawable();
            bg.setCornerRadius(dp(999));
            bg.setColor(Color.WHITE);
            bg.setStroke(dp(1), Color.parseColor("#D8D1C5"));
            chip.setBackground(bg);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
            lp.rightMargin = dp(8);
            chip.setLayoutParams(lp);
            chip.setOnClickListener(new View.OnClickListener() {
                @Override
                public void onClick(View v) {
                    urlInput.setText(item);
                    urlInput.setSelection(urlInput.getText().length());
                    setupStatus.setText("");
                }
            });
            recentRow.addView(chip);
        }
    }

    private String shareableUrl() {
        if (serverUrl.isEmpty()) return "";
        if (webView != null && !isSetupVisible() && offlineView.getVisibility() != View.VISIBLE) {
            String current = webView.getUrl();
            if (current != null && (current.startsWith("http://") || current.startsWith("https://"))) return current;
        }
        return serverUrl;
    }

    private void shareCurrentPage() {
        String url = shareableUrl();
        if (url.isEmpty()) {
            Toast.makeText(this, R.string.no_link_to_share, Toast.LENGTH_SHORT).show();
            return;
        }
        try {
            Intent send = new Intent(Intent.ACTION_SEND);
            send.setType("text/plain");
            send.putExtra(Intent.EXTRA_TEXT, url);
            startActivity(Intent.createChooser(send, getString(R.string.menu_share)));
        } catch (Exception e) {
            Toast.makeText(this, R.string.external_missing, Toast.LENGTH_SHORT).show();
        }
    }

    private void copyCurrentLink() {
        String url = shareableUrl();
        if (url.isEmpty()) {
            Toast.makeText(this, R.string.no_link_to_share, Toast.LENGTH_SHORT).show();
            return;
        }
        try {
            ClipboardManager clipboard = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
            if (clipboard != null) clipboard.setPrimaryClip(ClipData.newPlainText("BigRobot URL", url));
            Toast.makeText(this, R.string.link_copied, Toast.LENGTH_SHORT).show();
        } catch (Exception e) {
            Toast.makeText(this, R.string.no_link_to_share, Toast.LENGTH_SHORT).show();
        }
    }

    /** 版本号只从 AndroidManifest 读取，避免与构建脚本/包名多处手写漂移。 */
    private String resolveAppVersion() {
        try {
            PackageInfo info = getPackageManager().getPackageInfo(getPackageName(), 0);
            return info.versionName == null ? "" : info.versionName;
        } catch (Exception e) {
            return "";
        }
    }

    private void showAbout() {
        String server = serverUrl.isEmpty() ? getString(R.string.about_server_none) : getString(R.string.about_server, serverUrl);
        String message = getString(R.string.about_version, appVersion) + "\n"
                + getString(R.string.about_body) + "\n\n" + server;
        new AlertDialog.Builder(this)
                .setTitle(R.string.about_title)
                .setMessage(message)
                .setPositiveButton(android.R.string.ok, null)
                .show();
    }

    private void showMoreMenu() {
        PopupMenu popup = new PopupMenu(this, moreBtn);
        popup.getMenu().add(0, 1, 0, R.string.menu_share);
        popup.getMenu().add(0, 2, 1, R.string.menu_copy_link);
        popup.getMenu().add(0, 3, 2, R.string.menu_clear_session);
        popup.getMenu().add(0, 4, 3, R.string.menu_about);
        popup.setOnMenuItemClickListener(new PopupMenu.OnMenuItemClickListener() {
            @Override
            public boolean onMenuItemClick(MenuItem item) {
                switch (item.getItemId()) {
                    case 1:
                        shareCurrentPage();
                        return true;
                    case 2:
                        copyCurrentLink();
                        return true;
                    case 3:
                        confirmClearSession();
                        return true;
                    case 4:
                        showAbout();
                        return true;
                    default:
                        return false;
                }
            }
        });
        popup.show();
    }

    private void confirmClearSession() {
        new AlertDialog.Builder(this)
                .setTitle(R.string.clear_session_title)
                .setMessage(R.string.clear_session_body)
                .setPositiveButton(android.R.string.ok, new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        pendingBridgeToken = "";
                        final WebView target = webView;
                        CookieManager.getInstance().removeAllCookies(new ValueCallback<Boolean>() {
                            @Override
                            public void onReceiveValue(Boolean value) {
                                CookieManager.getInstance().flush();
                                mainHandler.post(new Runnable() {
                                    @Override
                                    public void run() {
                                        if (isFinishing() || isDestroyed()) return;
                                        WebStorage.getInstance().deleteAllData();
                                        WebView current = webView;
                                        if (current != null) {
                                            current.clearCache(true);
                                            current.clearFormData();
                                        }
                                        if (target != null && target == current && current != null && !serverUrl.isEmpty()) {
                                            loadConsole();
                                        }
                                    }
                                });
                            }
                        });
                        Toast.makeText(MainActivity.this, R.string.clear_session_done, Toast.LENGTH_SHORT).show();
                    }
                })
                .setNegativeButton(android.R.string.cancel, null)
                .show();
    }

    private boolean handleUrl(Uri uri) {
        if (uri == null) return true;
        String scheme = uri.getScheme();
        if ("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme)) {
            // 同源（协议 + 主机 + 端口）才算控制台内部链接；仅主机相同但端口/协议不同也丢给外部浏览器。
            if (!serverUrl.isEmpty() && ShellUtils.isSameOrigin(uri.toString(), serverUrl)) return false;
            openExternal(uri);
            return true;
        }
        if ("about".equalsIgnoreCase(scheme) || "javascript".equalsIgnoreCase(scheme) || "blob".equalsIgnoreCase(scheme)) {
            return false;
        }
        if ("mailto".equalsIgnoreCase(scheme) || "tel".equalsIgnoreCase(scheme)) {
            openExternal(uri);
            return true;
        }
        Toast.makeText(this, R.string.unsupported_link, Toast.LENGTH_SHORT).show();
        return true;
    }

    private void handleDownload(String url, String userAgent, String contentDisposition, String mimetype) {
        if (url == null || url.isEmpty()) return;
        if (url.startsWith("blob:")) {
            downloadBlob(url, contentDisposition, mimetype);
            return;
        }
        if (url.startsWith("http://") || url.startsWith("https://")) {
            String guessed = URLUtil.guessFileName(url, contentDisposition, mimetype);
            String filename = ShellUtils.sanitizeFilename(guessed, mimetype);
            if (Build.VERSION.SDK_INT < 29
                    && checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
                pendingDownloadUrl = url;
                pendingDownloadUserAgent = userAgent == null ? "" : userAgent;
                pendingDownloadFilename = filename;
                pendingDownloadMime = mimetype == null ? "" : mimetype;
                requestPermissions(new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE}, REQUEST_WRITE_PERMISSION);
                return;
            }
            startHttpDownloadNow(url, userAgent, filename, mimetype);
            return;
        }
        Toast.makeText(this, R.string.download_unsupported, Toast.LENGTH_SHORT).show();
    }

    private void startHttpDownloadNow(String url, String userAgent, String filename, String mimetype) {
        try {
            DownloadManager dm = (DownloadManager) getSystemService(DOWNLOAD_SERVICE);
            if (dm == null) {
                Toast.makeText(this, getString(R.string.download_failed, "DownloadManager unavailable"), Toast.LENGTH_SHORT).show();
                return;
            }
            DownloadManager.Request request = new DownloadManager.Request(Uri.parse(url));
            if (ShellUtils.shouldSendCookies(url, serverUrl)) {
                String cookie = CookieManager.getInstance().getCookie(url);
                if (cookie != null && !cookie.isEmpty()) request.addRequestHeader("Cookie", cookie);
            }
            if (userAgent != null && !userAgent.isEmpty()) request.addRequestHeader("User-Agent", userAgent);
            request.setTitle(filename);
            request.setDescription(getString(R.string.app_name));
            request.setMimeType(mimetype == null || mimetype.isEmpty() ? "application/octet-stream" : mimetype);
            request.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            request.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, filename);
            dm.enqueue(request);
            Toast.makeText(this, getString(R.string.download_started, filename), Toast.LENGTH_SHORT).show();
        } catch (Exception e) {
            Toast.makeText(this, getString(R.string.download_failed, e.getMessage() == null ? e.getClass().getSimpleName() : e.getMessage()), Toast.LENGTH_SHORT).show();
        }
    }

    private void downloadBlob(String url, String contentDisposition, String mimetype) {
        if (webView == null) return;
        String pageUrl = webView.getUrl();
        if (serverUrl.isEmpty() || pageUrl == null || !ShellUtils.isSameOrigin(pageUrl, serverUrl)) {
            Toast.makeText(this, R.string.download_untrusted, Toast.LENGTH_SHORT).show();
            return;
        }
        String guessed = URLUtil.guessFileName(url, contentDisposition, mimetype);
        if (contentDisposition == null || contentDisposition.trim().isEmpty() || guessed.isEmpty() || "downloadfile.bin".equals(guessed)) {
            guessed = "";
        }
        String filename = ShellUtils.sanitizeFilename(guessed, mimetype);
        final String toastName = filename;
        final String token = ShellUtils.newBridgeToken();
        pendingBridgeToken = token;
        String js = "(function(){var t=" + JSONObject.quote(token)
                + ";var u=" + JSONObject.quote(url)
                + ";var n=" + JSONObject.quote(filename)
                + ";var m=" + JSONObject.quote(mimetype == null ? "" : mimetype)
                + ";fetch(u).then(function(r){return r.blob();}).then(function(b){var fr=new FileReader();"
                + "fr.onload=function(){var s=String(fr.result||'');var i=s.indexOf(',');"
                + "if(i>=0){window.BigRobotAndroid.saveBase64(t,n,b.type||m||'application/octet-stream',s.substring(i+1));}"
                + "else{window.BigRobotAndroid.reportDownloadError(t,'empty blob');}};"
                + "fr.onerror=function(){window.BigRobotAndroid.reportDownloadError(t,'read failed');};fr.readAsDataURL(b);})"
                + ".catch(function(e){window.BigRobotAndroid.reportDownloadError(t,String(e&&e.message?e.message:e));});})();";
        webView.evaluateJavascript(js, null);
        Toast.makeText(this, getString(R.string.download_started, toastName), Toast.LENGTH_SHORT).show();
    }

    private String saveBlob(String name, String mime, byte[] bytes) throws IOException {
        String mimeType = mime == null || mime.trim().isEmpty() ? "application/octet-stream" : mime;
        if (Build.VERSION.SDK_INT >= 29) {
            ContentValues values = new ContentValues();
            values.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
            values.put(MediaStore.MediaColumns.MIME_TYPE, mimeType);
            values.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS);
            Uri uri = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
            if (uri == null) throw new IOException("MediaStore insert failed");
            OutputStream out = null;
            try {
                out = getContentResolver().openOutputStream(uri);
                if (out == null) throw new IOException("openOutputStream returned null");
                out.write(bytes);
                out.flush();
            } finally {
                if (out != null) {
                    try {
                        out.close();
                    } catch (IOException ignored) {
                    }
                }
            }
            return name;
        }
        File dir;
        if (checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED) {
            dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
        } else {
            File base = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
            dir = base != null ? base : new File(getFilesDir(), "downloads");
        }
        if (!dir.exists() && !dir.mkdirs()) throw new IOException("无法创建下载目录");
        File file = uniqueFile(dir, name);
        FileOutputStream fos = null;
        try {
            fos = new FileOutputStream(file);
            fos.write(bytes);
            fos.flush();
        } finally {
            if (fos != null) {
                try {
                    fos.close();
                } catch (IOException ignored) {
                }
            }
        }
        return file.getAbsolutePath();
    }

    private static File uniqueFile(File dir, String name) {
        File file = new File(dir, name);
        if (!file.exists()) return file;
        int dot = name.lastIndexOf('.');
        String stem = dot > 0 ? name.substring(0, dot) : name;
        String ext = dot > 0 ? name.substring(dot) : "";
        for (int i = 1; i < 1000; i++) {
            File candidate = new File(dir, stem + " (" + i + ")" + ext);
            if (!candidate.exists()) return candidate;
        }
        return new File(dir, stem + "-" + System.currentTimeMillis() + ext);
    }

    private final class DownloadBridge {
        @JavascriptInterface
        public void saveBase64(final String token, final String name, final String mime, final String base64) {
            mainHandler.post(new Runnable() {
                @Override
                public void run() {
                    if (!ShellUtils.bridgeTokenValid(pendingBridgeToken, token)) return;
                    pendingBridgeToken = "";
                    if (webView == null || serverUrl.isEmpty()) {
                        Toast.makeText(MainActivity.this, R.string.download_untrusted, Toast.LENGTH_SHORT).show();
                        return;
                    }
                    String pageUrl = webView.getUrl();
                    // 桥接只接受同源控制台页面调用：别的主机、协议或端口都不允许落盘。
                    if (pageUrl == null || !ShellUtils.isSameOrigin(pageUrl, serverUrl)) {
                        Toast.makeText(MainActivity.this, R.string.download_untrusted, Toast.LENGTH_SHORT).show();
                        return;
                    }
                    final String safeName = ShellUtils.sanitizeFilename(name, mime);
                    final String mimeType = mime == null ? "" : mime;
                    new Thread(new Runnable() {
                        @Override
                        public void run() {
                            try {
                                byte[] bytes = Base64.decode(base64 == null ? "" : base64, Base64.DEFAULT);
                                final String location = saveBlob(safeName, mimeType, bytes);
                                mainHandler.post(new Runnable() {
                                    @Override
                                    public void run() {
                                        Toast.makeText(MainActivity.this, getString(R.string.download_saved, location), Toast.LENGTH_LONG).show();
                                    }
                                });
                            } catch (final Exception e) {
                                mainHandler.post(new Runnable() {
                                    @Override
                                    public void run() {
                                        String msg = e.getMessage() == null ? e.getClass().getSimpleName() : e.getMessage();
                                        Toast.makeText(MainActivity.this, getString(R.string.download_save_failed, msg), Toast.LENGTH_LONG).show();
                                    }
                                });
                            }
                        }
                    }).start();
                }
            });
        }

        @JavascriptInterface
        public void reportDownloadError(final String token, final String message) {
            mainHandler.post(new Runnable() {
                @Override
                public void run() {
                    if (!ShellUtils.bridgeTokenValid(pendingBridgeToken, token)) return;
                    pendingBridgeToken = "";
                    Toast.makeText(MainActivity.this, getString(R.string.download_failed, message == null ? "unknown" : message), Toast.LENGTH_LONG).show();
                }
            });
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == REQUEST_FILE_CHOOSER) {
            if (filePathCallback == null) return;
            Uri[] results = null;
            if (resultCode == RESULT_OK && data != null) {
                ClipData clip = data.getClipData();
                if (clip != null && clip.getItemCount() > 0) {
                    results = new Uri[clip.getItemCount()];
                    for (int i = 0; i < clip.getItemCount(); i++) {
                        results[i] = clip.getItemAt(i).getUri();
                    }
                } else if (data.getData() != null) {
                    results = new Uri[]{data.getData()};
                }
            }
            filePathCallback.onReceiveValue(results);
            filePathCallback = null;
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        if (requestCode == REQUEST_WRITE_PERMISSION) {
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            if (granted && !pendingDownloadUrl.isEmpty()) {
                startHttpDownloadNow(pendingDownloadUrl, pendingDownloadUserAgent, pendingDownloadFilename, pendingDownloadMime);
            } else {
                Toast.makeText(this, R.string.download_permission_needed, Toast.LENGTH_SHORT).show();
            }
            pendingDownloadUrl = "";
            pendingDownloadUserAgent = "";
            pendingDownloadFilename = "";
            pendingDownloadMime = "";
            return;
        }
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
    }

    private void registerNetworkCallback() {
        try {
            connectivityManager = (ConnectivityManager) getSystemService(CONNECTIVITY_SERVICE);
            if (connectivityManager == null) return;
            networkCallback = new ConnectivityManager.NetworkCallback() {
                @Override
                public void onAvailable(Network network) {
                    mainHandler.post(new Runnable() {
                        @Override
                        public void run() {
                            maybeAutoReconnect();
                        }
                    });
                }
            };
            NetworkRequest request = new NetworkRequest.Builder()
                    .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                    .build();
            connectivityManager.registerNetworkCallback(request, networkCallback);
        } catch (Exception e) {
            networkCallback = null;
        }
    }

    private void unregisterNetworkCallback() {
        if (connectivityManager != null && networkCallback != null) {
            try {
                connectivityManager.unregisterNetworkCallback(networkCallback);
            } catch (Exception ignored) {
            }
        }
        networkCallback = null;
    }

    private void maybeAutoReconnect() {
        if (webView == null || serverUrl.isEmpty() || isSetupVisible()) return;
        if (offlineView.getVisibility() == View.VISIBLE) {
            offlineView.setVisibility(View.GONE);
            offlineDetail.setText(R.string.offline_detail_default);
            webView.loadUrl(serverUrl + "/");
        }
    }

    private void openExternal(Uri uri) {
        String scheme = uri == null ? null : uri.getScheme();
        if (scheme == null || !("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme)
                || "mailto".equalsIgnoreCase(scheme) || "tel".equalsIgnoreCase(scheme))) {
            Toast.makeText(this, R.string.unsupported_link, Toast.LENGTH_SHORT).show();
            return;
        }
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
        if (webView != null) {
            try {
                webView.saveState(outState);
            } catch (Exception ignored) {
            }
        }
    }

    @Override
    public void onBackPressed() {
        if (offlineView.getVisibility() == View.VISIBLE) {
            showSetup();
            return;
        }
        if (isSetupVisible()) {
            if (webView != null && webView.getUrl() != null && !webView.getUrl().isEmpty()
                    && !"about:blank".equals(webView.getUrl())) {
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
        try {
            CookieManager.getInstance().flush();
        } catch (Exception ignored) {
        }
    }

    @Override
    protected void onDestroy() {
        pendingBridgeToken = "";
        unregisterNetworkCallback();
        if (webView != null) {
            try {
                webView.stopLoading();
                webView.setWebViewClient(null);
                webView.setWebChromeClient(null);
                webView.removeJavascriptInterface("BigRobotAndroid");
                webView.destroy();
            } catch (Exception ignored) {
            }
            webView = null;
        }
        super.onDestroy();
    }
}