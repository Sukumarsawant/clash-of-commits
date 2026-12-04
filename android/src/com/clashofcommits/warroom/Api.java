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

    static String base(Context c) {
        String u = prefs(c).getString("url", DEFAULT_URL).trim();
        return u.endsWith("/") ? u.substring(0, u.length() - 1) : u;
    }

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
        int code = con.getResponseCode();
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

    static String pct(double v) {
        return Math.round(v * 100) + "%";
    }
}
