package com.clashofcommits.warroom;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** Tiny HTTP + settings helper. The War Room backend runs on the PC; inside LDPlayer the PC is 10.0.2.2. */
final class Api {
    static final String DEFAULT_URL = "http://10.0.2.2:8000";

    private Api() {}

    static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("warroom", Context.MODE_PRIVATE);
    }

    private static volatile String working;   // last address that answered /health

    /** The backend address: the one that worked last time, else the first candidate that answers right now. */
    static String base(Context c) {
        String w = working;
        if (w != null) return w;
        if (android.os.Looper.myLooper() == android.os.Looper.getMainLooper()) {  // no network on the UI thread
            String saved0 = prefs(c).getString("url", DEFAULT_URL).trim();
            return saved0.endsWith("/") ? saved0.substring(0, saved0.length() - 1) : saved0;
        }
        java.util.List<String> cand = new java.util.ArrayList<>();
        String saved = prefs(c).getString("url", DEFAULT_URL).trim();
        cand.add(saved.endsWith("/") ? saved.substring(0, saved.length() - 1) : saved);
        cand.add("http://127.0.0.1:8000");     // adb reverse tunnel (adb reverse tcp:8000 tcp:8000)
        cand.add("http://10.0.2.2:8000");      // classic emulator -> PC alias
        for (String ip : HostIps.IPS) cand.add("http://" + ip + ":8000");
        try {
            android.net.ConnectivityManager cm = c.getSystemService(android.net.ConnectivityManager.class);
            android.net.LinkProperties lp = cm.getLinkProperties(cm.getActiveNetwork());
            if (lp != null) for (android.net.RouteInfo r : lp.getRoutes()) {
                java.net.InetAddress g = r.getGateway();
                if (g instanceof java.net.Inet4Address && !g.isAnyLocalAddress()) cand.add("http://" + g.getHostAddress() + ":8000");
            }
        } catch (Exception ignored) {}
        for (String u : new java.util.LinkedHashSet<>(cand)) {
            try {
                if ("ok".equals(get(u + "/health", 1500).optString("status"))) {
                    working = u;
                    prefs(c).edit().putString("url", u).apply();
                    return u;
                }
            } catch (Exception ignored) {}
        }
        return cand.get(0);  // nothing answered: the caller reports the connection error for this address
    }

    /** Forget the cached address (the network changed): the next base() call searches again. */
    static void forgetBackend() { working = null; }

    static JSONObject get(String url, int timeoutMs) throws Exception {
        return call("GET", url, null, timeoutMs);
    }

    static JSONObject post(String url, JSONObject body, int timeoutMs) throws Exception {
        return call("POST", url, body, timeoutMs);
    }

    private static volatile HttpURLConnection active;

    /** Cancel the request in flight (the reading thread then fails at once). */
    static void abort() {
        HttpURLConnection c = active;
        if (c != null) c.disconnect();
    }

    private static JSONObject call(String method, String url, JSONObject body, int timeoutMs) throws Exception {
        HttpURLConnection con = (HttpURLConnection) new URL(url).openConnection();
        if (timeoutMs > 20000) active = con;  // only the long calls (scout/attack) are cancellable
        con.setRequestMethod(method);
        con.setConnectTimeout(5000);
        con.setReadTimeout(timeoutMs);
        con.setRequestProperty("Accept", "application/json");
        if (body != null) {
            con.setDoOutput(true);
            con.setRequestProperty("Content-Type", "application/json");
            try (OutputStream os = con.getOutputStream()) {
                os.write(body.toString().getBytes(StandardCharsets.UTF_8));
            }
        }
        int code;
        try {
            code = con.getResponseCode();
        } catch (java.io.IOException e) {
            forgetBackend();
            throw e;
        }
        InputStream in = code >= 400 ? con.getErrorStream() : con.getInputStream();
        String text = read(in);
        con.disconnect();
        if (active == con) active = null;
        JSONObject json = text.isEmpty() ? new JSONObject() : new JSONObject(text);
        if (code >= 400) {
            Object detail = json.opt("detail");
            throw new Exception("HTTP " + code + ": " + (detail != null ? detail.toString() : text));
        }
        return json;
    }

    private static String read(InputStream in) throws Exception {
        if (in == null) return "";
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
        in.close();
        return new String(out.toByteArray(), StandardCharsets.UTF_8);
    }

    /** Request body for /scout from the saved settings. */
    static JSONObject scoutBody(Context c) throws Exception {
        SharedPreferences p = prefs(c);
        JSONObject b = new JSONObject();
        String tag = p.getString("tag", "").trim();
        String army = p.getString("army", "profile: sample_attacker_th16.json");
        if (!tag.isEmpty()) {
            b.put("attacker_tag", tag);
        } else if (army.startsWith("army: ")) {
            b.put("custom_army_file", army.substring(6));
        } else {
            b.put("attacker_file", army.replace("profile: ", ""));
        }
        String enemy = p.getString("enemy", "").trim();
        if (!enemy.isEmpty()) b.put("defender_tag", enemy);
        JSONArray rules = new JSONArray();
        for (String r : p.getString("rules", "").split(",")) {
            if (!r.trim().isEmpty()) rules.put(r.trim());
        }
        b.put("rules", rules);
        return b;
    }

    /** Request body for /village/scout (DEFENSE PLAN): your tag (heroes + war schedule from the API),
     *  the village file picked in settings (levels, builders' timers), and your rules. */
    static JSONObject villageBody(Context c) throws Exception {
        SharedPreferences p = prefs(c);
        JSONObject b = new JSONObject();
        String tag = p.getString("tag", "").trim();
        if (!tag.isEmpty()) b.put("player_tag", tag);
        String village = p.getString("village", "").trim();
        if (!village.isEmpty() && !village.startsWith("(")) b.put("village_file", village);
        JSONArray rules = new JSONArray();
        for (String r : p.getString("rules", "").split(",")) {
            if (!r.trim().isEmpty()) rules.put(r.trim());
        }
        b.put("rules", rules);
        if (guidesOn(c)) {  // the yellow guide marks: the player lines the village up with them
            float[] k = CornerView.defaults();
            JSONArray cs = new JSONArray();
            for (int i = 0; i < 4; i++) cs.put(new JSONArray().put(k[2 * i]).put(k[2 * i + 1]));
            b.put("corners", cs);
        }
        return b;
    }

    /** Corner guides are on unless the player turned them off with the ⌖ button. */
    static boolean guidesOn(Context c) { return prefs(c).getBoolean("guides", true); }

    static String pct(double v) {
        return Math.round(v * 100) + "%";
    }
}
