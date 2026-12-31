package top.badhope.bigrobot;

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
        String s = body.trim();
        int len = s.length();
        if (len < 2 || s.charAt(0) != '{' || s.charAt(len - 1) != '}') return false;
        int end = len - 1;
        int i = 1;
        boolean codeZero = false;
        while (true) {
            i = skipWs(s, i, end);
            if (i >= end) return false;
            if (s.charAt(i) != '"') return false;
            int[] next = new int[1];
            String key = readString(s, i, end, next);
            if (key == null) return false;
            i = skipWs(s, next[0], end);
            if (i >= end || s.charAt(i) != ':') return false;
            int valStart = skipWs(s, i + 1, end);
            if (valStart >= end) return false;
            int valEnd = skipValue(s, valStart, end);
            if (valEnd < 0) return false;
            if ("code".equals(key)) {
                codeZero = "0".equals(s.substring(valStart, valEnd));
            }
            i = skipWs(s, valEnd, end);
            if (i >= end) return true && codeZero;
            if (s.charAt(i) != ',') return false;
            i++;
        }
    }

    private static int skipWs(String s, int i, int end) {
        while (i < end && Character.isWhitespace(s.charAt(i))) i++;
        return i;
    }

    /** 读一个 JSON 字符串（含转义），返回原始内容，next[0] 指向结束引号之后。 */
    private static String readString(String s, int start, int end, int[] next) {
        if (start >= end || s.charAt(start) != '"') return null;
        int i = start + 1;
        while (i < end) {
            char c = s.charAt(i);
            if (c == '\\') {
                i += 2;
                continue;
            }
            if (c == '"') {
                next[0] = i + 1;
                return s.substring(start + 1, i);
            }
            i++;
        }
        return null;
    }

    /** 跳过一个 JSON 值，返回结束位置；结构不完整返回 -1。 */
    private static int skipValue(String s, int start, int end) {
        if (start >= end) return -1;
        char first = s.charAt(start);
        if (first == '"') {
            int[] next = new int[1];
            return readString(s, start, end, next) == null ? -1 : next[0];
        }
        if (first == '{' || first == '[') {
            int depth = 0;
            int i = start;
            while (i < end) {
                char c = s.charAt(i);
                if (c == '"') {
                    int[] next = new int[1];
                    if (readString(s, i, end, next) == null) return -1;
                    i = next[0];
                    continue;
                }
                if (c == '{' || c == '[') depth++;
                else if (c == '}' || c == ']') {
                    depth--;
                    if (depth == 0) return i + 1;
                }
                i++;
            }
            return -1;
        }
        int i = start;
        while (i < end && s.charAt(i) != ',' && s.charAt(i) != '}' && !Character.isWhitespace(s.charAt(i))) i++;
        return i;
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
