package top.badhope.bigrobot;

import java.net.URI;
import java.util.Locale;
import java.util.regex.Pattern;

/** 与 Android 框架解耦的纯 Java 工具，供 MainActivity 与 JVM 单测共用。 */
public final class ShellUtils {
    private static final Pattern HEALTH_CODE = Pattern.compile("\"code\"\\s*:\\s*0");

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
        String path = uri.getRawPath();
        if (path == null) path = "";
        while (path.endsWith("/")) path = path.substring(0, path.length() - 1);
        return scheme.toLowerCase(Locale.ROOT) + "://" + authority + path;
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

    public static boolean isHealthPayload(String body) {
        return body != null && HEALTH_CODE.matcher(body).find();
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
