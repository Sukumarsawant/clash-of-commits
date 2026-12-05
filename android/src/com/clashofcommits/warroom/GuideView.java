package com.clashofcommits.warroom;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.view.View;

/**
 * Fixed corner guides: a small "V" at each corner of where the village should sit on screen (only the corners,
 * no outline). The player pans/zooms the GAME until the village's corners sit in these marks, so the scout
 * and the attack always see the base the same way. Touch-through: it never takes a touch.
 */
public class GuideView extends View {
    private float[] k;  // top, right, bottom, left as screen fractions [u0,v0, ..., u3,v3]
    private final Paint dark = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint bright = new Paint(Paint.ANTI_ALIAS_FLAG);

    public GuideView(Context c, float[] corners) {
        super(c);
        k = corners;
        for (Paint p : new Paint[]{dark, bright}) {
            p.setStyle(Paint.Style.STROKE);
            p.setStrokeCap(Paint.Cap.ROUND);
        }
        dark.setColor(Color.argb(170, 0, 0, 0));
        bright.setColor(Color.rgb(250, 204, 21));
    }

    void setCorners(float[] corners) { k = corners; invalidate(); }

    @Override
    protected void onDraw(Canvas c) {
        if (k == null) return;
        float w = getWidth(), h = getHeight(), dp = getResources().getDisplayMetrics().density;
        float arm = 34 * dp;
        dark.setStrokeWidth(6 * dp);
        bright.setStrokeWidth(3 * dp);
        for (int i = 0; i < 4; i++) {
            float x = k[2 * i] * w, y = k[2 * i + 1] * h;
            for (int n : new int[]{(i + 1) % 4, (i + 3) % 4}) {  // short arms along the two diamond edges
                float dx = k[2 * n] * w - x, dy = k[2 * n + 1] * h - y;
                float len = (float) Math.hypot(dx, dy);
                if (len < 1) continue;
                float ex = x + dx / len * arm, ey = y + dy / len * arm;
                c.drawLine(x, y, ex, ey, dark);
                c.drawLine(x, y, ex, ey, bright);
            }
        }
    }
}
