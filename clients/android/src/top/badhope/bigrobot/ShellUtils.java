package top.badhope.bigrobot;

import com.eclipsesource.json.Json;
import com.eclipsesource.json.JsonValue;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Locale;
import java.util.UUID;

/** 与 Android 框架解耦的纯 Java 工具，供 MainActivity 与 JVM 单测共用。 */
public final class ShellUtils {
    private ShellUtils() {}

    public static String normalizeUrl(String raw) {
        String value = raw == null ? "" : raw.trim();
        if (value.isEmpty()) return "";
        if (!value.matches("^[a-zA-Z][a-zA-Z0-9+.-]*://.*")) value = "http://" + value;
        URI uri;
        try {
            uri = new URI(value);
        } catch (Exception e) {
            return "";
        }
        String scheme = uri.getScheme();
        String authority = uri.getRawAuthority();
        if (scheme == null) return "";
        if (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme)) return "";
        if (uri.getRawUserInfo() != null || authority == null || authority.isEmpty() || authority.contains("@")) {
            return "";
        }
        String host = uri.getHost();
        if (host == null || host.isEmpty()) return "";
        int port = uri.getPort();
        // Java 的 URI 不校验端口范围（:99999 也能过），空端口（host:）也会残留进地址；这里统一拒绝。
        if (port > 65535 || port < -1) return "";
        if (port == -1 && authority.endsWith(":")) return "";
        String path = uri.getRawPath();
        if (path == null) path = "";
        while (path.endsWith("/")) path = path.substring(0, path.length() - 1);
        return scheme.toLowerCase(Locale.ROOT) + "://" + authority + path;
    }

    /** 为一次 blob 导出生成不可猜测的一次性桥接令牌。 */
    public static String newBridgeToken() {
        return UUID.randomUUID().toString();
    }

    /** 常量时间比较桥接令牌；任一侧为空/缺失都拒绝。 */
    public static boolean bridgeTokenValid(String expected, String provided) {
        if (expected == null || provided == null || expected.isEmpty() || provided.isEmpty()) return false;
        byte[] a = expected.getBytes(StandardCharsets.UTF_8);
        byte[] b = provided.getBytes(StandardCharsets.UTF_8);
        return MessageDigest.isEqual(a, b);
    }

    public static String hostOf(String url) {
        if (url == null || url.isEmpty()) return "";
        try {
            URI uri = new URI(url);
            String host = uri.getHost();
            return host == null ? "" : host;
        } catch (Exception e) {
            return "";
        }
    }

    /** 严格同源（协议 + 主机 + 有效端口），未省略端口时按协议默认端口补全。 */
    /** 仅对控制台同源下载附带会话 Cookie，跨域下载不泄露登录态。 */
    public static boolean shouldSendCookies(String downloadUrl, String serverUrl) {
        return serverUrl != null && !serverUrl.isEmpty() && isSameOrigin(downloadUrl, serverUrl);
    }

    public static boolean isSameOrigin(String a, String b) {
        URI x = parseHttpUri(a);
        URI y = parseHttpUri(b);
        if (x == null || y == null) return false;
        if (!x.getScheme().equalsIgnoreCase(y.getScheme())) return false;
        if (effectivePort(x) != effectivePort(y)) return false;
        String hx = normalizedHost(x.getHost());
        String hy = normalizedHost(y.getHost());
        return !hx.isEmpty() && hx.equals(hy);
    }

    private static URI parseHttpUri(String raw) {
        if (raw == null) return null;
        URI uri;
        try {
            uri = new URI(raw.trim());
        } catch (Exception e) {
            return null;
        }
        String scheme = uri.getScheme();
        if (scheme == null) return null;
        if (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme)) return null;
        if (uri.getRawUserInfo() != null) return null;
        String authority = uri.getRawAuthority();
        if (authority == null || authority.isEmpty() || authority.contains("@")) return null;
        if (uri.getHost() == null || uri.getHost().isEmpty()) return null;
        int port = uri.getPort();
        if (port > 65535 || port < -1) return null;
        if (port == -1 && authority.endsWith(":")) return null;
        return uri;
    }

    private static int effectivePort(URI uri) {
        int port = uri.getPort();
        if (port != -1) return port;
        return "https".equalsIgnoreCase(uri.getScheme()) ? 443 : 80;
    }

    private static String normalizedHost(String host) {
        String h = host == null ? "" : host.trim().toLowerCase(Locale.ROOT);
        if (h.startsWith("[") && h.endsWith("]")) h = h.substring(1, h.length() - 1);
        return h;
    }

    /** 只认顶层 JSON 对象的 "code" 字段且值必须恰好是整数 0（不接受 0.5、字符串或嵌套对象里的 code）。 */
    public static boolean isHealthPayload(String body) {
        if (body == null) return false;
        try {
            JsonValue root = Json.parse(body);
            if (!root.isObject()) return false;
            JsonValue code = root.asObject().get("code");
            return code != null && code.isNumber() && "0".equals(code.toString());
        } catch (RuntimeException e) {
            return false;
        }
    }

    public static String extForMime(String mime) {
        if (mime == null) return ".bin";
        String m = mime.toLowerCase(Locale.ROOT);
        if (m.contains("json")) return ".json";
        if (m.contains("pdf")) return ".pdf";
        if (m.contains("csv")) return ".csv";
        if (m.contains("plain")) return ".txt";
        if (m.contains("png")) return ".png";
        if (m.contains("jpeg") || m.contains("jpg")) return ".jpg";
        if (m.contains("webp")) return ".webp";
        if (m.contains("zip")) return ".zip";
        if (m.contains("html")) return ".html";
        return ".bin";
    }

    public static String sanitizeFilename(String raw, String mime) {
        String name = raw == null ? "" : raw.trim();
        name = name.replaceAll("[\\\\/:*?\"<>|\\x00-\\x1F]", "_");
        if (name.equals("") || name.equals(".") || name.equals("..")) {
            name = "download-" + System.currentTimeMillis() + extForMime(mime);
        } else {
            int dot = name.lastIndexOf('.');
            boolean hasExtension = false;
            if (dot > 0 && name.length() - dot >= 2 && name.length() - dot <= 10) {
                String tail = name.substring(dot + 1);
                hasExtension = tail.matches("[A-Za-z0-9]+");
            }
            if (!hasExtension) name += extForMime(mime);
        }
        if (name.length() > 180) {
            int dot = name.lastIndexOf('.');
            String ext = dot >= 0 && name.length() - dot <= 12 ? name.substring(dot) : "";
            name = name.substring(0, 180 - ext.length()) + ext;
        }
        return name;
    }
}
