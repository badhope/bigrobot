package top.badhope.bigrobot;

public class ShellUtilsTest {
    private static int count = 0;

    private static void check(boolean cond, String label) {
        count++;
        if (!cond) throw new AssertionError("FAILED: " + label);
    }

    private static void eq(String actual, String expected, String label) {
        check(expected.equals(actual), label + " expected=[" + expected + "] actual=[" + actual + "]");
    }

    public static void main(String[] args) {
        eq(ShellUtils.normalizeUrl("http://127.0.0.1:5300/"), "http://127.0.0.1:5300", "trailing slash");
        eq(ShellUtils.normalizeUrl("192.168.1.10:5300/console/"), "http://192.168.1.10:5300/console", "implicit scheme+path");
        eq(ShellUtils.normalizeUrl("HTTPS://Robot.Example.com///"), "https://Robot.Example.com", "scheme lower + slash trim");
        eq(ShellUtils.normalizeUrl("http://localhost:5300/?x=1#frag"), "http://localhost:5300", "strip query/fragment");
        eq(ShellUtils.normalizeUrl(""), "", "empty");
        eq(ShellUtils.normalizeUrl("javascript:alert(1)"), "", "reject javascript");
        eq(ShellUtils.normalizeUrl("ftp://host/"), "", "reject ftp");
        eq(ShellUtils.normalizeUrl("http://user:pass@host/"), "", "reject credentials");
        eq(ShellUtils.normalizeUrl("not a url"), "", "reject invalid");
        eq(ShellUtils.normalizeUrl("http://[::1]:5300/"), "http://[::1]:5300", "ipv6");
        eq(ShellUtils.normalizeUrl("http://host:99999/"), "", "reject out-of-range port");
        eq(ShellUtils.normalizeUrl("http://host:/"), "", "reject empty port");
        eq(ShellUtils.normalizeUrl("http://host:abc/"), "", "reject nonnumeric port");
        check(ShellUtils.isSameOrigin("http://a:5300/x", "http://a:5300/"), "same origin path ignored");
        check(!ShellUtils.isSameOrigin("https://a:5300/", "http://a:5300/"), "scheme differs");
        check(!ShellUtils.isSameOrigin("http://a:5301/", "http://a:5300/"), "port differs");
        check(!ShellUtils.isSameOrigin("http://a:5300/", "http://a/"), "default port differs from explicit");
        check(ShellUtils.isSameOrigin("http://a/", "http://A:80/"), "default port + host case");
        check(ShellUtils.shouldSendCookies("http://a:5300/file", "http://a:5300/"), "cookies same origin");
        check(!ShellUtils.shouldSendCookies("https://cdn.test/file", "http://a:5300/"), "cookies cross origin");
        check(!ShellUtils.shouldSendCookies("http://a:5300/file", ""), "cookies empty server");
        check(!ShellUtils.shouldSendCookies("http://a:5300/file", null), "cookies null server");
        check(!ShellUtils.shouldSendCookies(null, "http://a:5300/"), "cookies null download");
        check(ShellUtils.isSameOrigin("https://[::1]/x", "https://[::1]:443/"), "ipv6 default port");
        check(!ShellUtils.isSameOrigin("https://a:5300/", "http://a:5300/"), "https scheme differs");
        check(!ShellUtils.isSameOrigin("javascript:alert(1)", "http://a/"), "non-http scheme");
        check(!ShellUtils.isSameOrigin("http://u@a/", "http://a/"), "userinfo rejected");
        check(!ShellUtils.isSameOrigin("http://a:99999/", "http://a/"), "invalid port rejected");
        String tok = ShellUtils.newBridgeToken();
        check(tok != null && tok.length() == 36, "bridge token uuid shape");
        check(!tok.equals(ShellUtils.newBridgeToken()), "bridge tokens unique");
        check(ShellUtils.bridgeTokenValid(tok, tok), "bridge token valid");
        check(!ShellUtils.bridgeTokenValid(null, tok), "bridge token null expected");
        check(!ShellUtils.bridgeTokenValid(tok, null), "bridge token null provided");
        check(!ShellUtils.bridgeTokenValid("", ""), "bridge token both empty");
        check(!ShellUtils.bridgeTokenValid(tok, tok + "x"), "bridge token mismatch suffix");
        check(!ShellUtils.bridgeTokenValid(tok, tok.substring(0, 35)), "bridge token prefix mismatch");
        eq(ShellUtils.hostOf("http://127.0.0.1:5300/login"), "127.0.0.1", "hostOf");
        eq(ShellUtils.hostOf(""), "", "hostOf empty");
        eq(ShellUtils.hostOf("not a url"), "", "hostOf invalid");
        check(ShellUtils.isHealthPayload("{\"code\":0,\"msg\":\"ok\"}"), "health code 0");
        check(ShellUtils.isHealthPayload("{\"code\": 0 }"), "health code 0 spaces");
        check(ShellUtils.isHealthPayload("{\"msg\":\"ok\",\"code\":0}"), "health code 0 trailing key");
        check(ShellUtils.isHealthPayload("{\"data\":{\"nested\":[1,2]},\"code\":0,\"msg\":\"o}k\"}"), "health nested before code");
        check(!ShellUtils.isHealthPayload("{\"code\":0.5}"), "health reject float 0.5");
        check(!ShellUtils.isHealthPayload("{\"code\":\"0\"}"), "health reject string 0");
        check(!ShellUtils.isHealthPayload("{\"nested\":{\"code\":0}}"), "health reject nested code");
        check(!ShellUtils.isHealthPayload("{\"code\":1,\"msg\":\"fail\"}"), "health code 1");
        check(!ShellUtils.isHealthPayload("{\"code\":0,}"), "health reject trailing comma");
        check(!ShellUtils.isHealthPayload("{\"code\":0,\"x\":garbage}"), "health reject bare token");
        check(!ShellUtils.isHealthPayload("{\"x\":, \"code\":0}"), "health reject missing value");
        check(!ShellUtils.isHealthPayload("{\"x\":[}],\"code\":0}"), "health reject mismatched nesting");
        check(!ShellUtils.isHealthPayload("{\"code\":0} trailing"), "health reject trailing text");
        check(!ShellUtils.isHealthPayload("{'code':0}"), "health reject single quotes");
        check(!ShellUtils.isHealthPayload("{\"code\":-0}"), "health reject negative zero");
        check(!ShellUtils.isHealthPayload("{\"code\":0e0}"), "health reject exponent zero");
        check(!ShellUtils.isHealthPayload("[0]"), "health reject array root");
        check(!ShellUtils.isHealthPayload("random 0 text"), "health false positive");
        check(!ShellUtils.isHealthPayload(null), "health null");
        eq(ShellUtils.extForMime("application/json"), ".json", "mime json");
        eq(ShellUtils.extForMime("text/plain; charset=utf-8"), ".txt", "mime plain");
        eq(ShellUtils.extForMime("image/jpeg"), ".jpg", "mime jpeg");
        eq(ShellUtils.extForMime(null), ".bin", "mime null");
        eq(ShellUtils.sanitizeFilename("../../etc/passwd", "text/plain"), ".._.._etc_passwd.txt", "sanitize traversal + ext");
        eq(ShellUtils.sanitizeFilename("a/b\\c:d*e?f\"g<h>i|j.txt", "text/plain"), "a_b_c_d_e_f_g_h_i_j.txt", "sanitize forbidden chars");
        check(ShellUtils.sanitizeFilename("", "application/json").matches("download-\\d+\\.json"), "empty generated name");
        check(ShellUtils.sanitizeFilename("..", "application/pdf").matches("download-\\d+\\.pdf"), "dotdot generated name");
        eq(ShellUtils.sanitizeFilename("report", "application/pdf"), "report.pdf", "append ext when missing");
        eq(ShellUtils.sanitizeFilename("report.json", "application/pdf"), "report.json", "keep valid ext");
        eq(ShellUtils.sanitizeFilename("archive.v2.tar.gz", "application/gzip"), "archive.v2.tar.gz", "keep multi ext");
        String longName = ShellUtils.sanitizeFilename("abcdefghijklmnopqrstuvwxyz0123456789abcdefghijklmnopqrstuvwxyz0123456789abcdefghijklmnopqrstuvwxyz0123456789abcdefghijklmnopqrstuvwxyz0123456789abcdefghijklmnopqrstuvwxyz0123456789abcdefghijklmnopqrstuvwxyz0123456789.json", "application/json");
        check(longName.length() <= 180, "length bounded");
        check(longName.endsWith(".json"), "length keeps ext");
        System.out.println("ShellUtilsTest: " + count + " checks passed");
    }
}
