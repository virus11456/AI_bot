#pragma once
#include <stdint.h>

namespace sprout3d {

enum class Mode { Idle, Listening, Thinking, Speaking };

namespace detail {

inline uint16_t rgb(int r, int g, int b) {
    return uint16_t(((r & 248) << 8) | ((g & 252) << 3) | (b >> 3));
}

inline int wave(uint32_t t, unsigned period) {
    static const int8_t cycle[] = {
        0, 12, 24, 36, 45, 53, 59, 63, 64, 63, 59, 53, 45, 36, 24, 12,
        0,-12,-24,-36,-45,-53,-59,-63,-64,-63,-59,-53,-45,-36,-24,-12
    };
    unsigned pos = (t % period) * 512 / period;
    int i = pos / 16;
    return cycle[i] + (cycle[(i+1)&31] - cycle[i]) * int(pos%16) / 16;
}

inline int square(int v) { return v*v; }

// The largest radius in normalized space is 64.
inline int root(int v) {
    int x = 0;
    for (int k=64; k; k/=2) {
        if (square(x+k) <= v) x += k;
    }
    return x;
}

struct Scene {
    uint16_t *out;
    Mode mode;
    int yaw, pitch, blink, mouth;
    enum Material { Peach, Leaf, Skin, Foot, Mint, Flame, Shade, Seed };

    uint16_t pigment(Material mat, int x, int y, int z) const {
        // Diffuse key from upper left, warm edge light and a specular spot.
        int d = (z*47 - x*27 - y*37 + 4096) / 64;
        d = d < 0 ? 0 : (d > 128 ? 128 : d);
        int rim = z < 24 ? 24-z : 0;
        if (mat == Leaf) {
            int vein = (y > -5 && y < 5 && x < 35) ? 24 : 0;
            return rgb(15+d+vein, 85+d+vein, 53+d/3);
        }
        if (mat == Shade) return rgb(18,36,50);
        if (mat == Mint) return rgb(28+d, 122+d, 120+d);
        if (mat == Flame) return rgb(255,145+d/2,58+d);
        if (mat == Seed) return rgb(255,235,146);
        if (mat == Foot) return rgb(141+d*3/4,47+d/2,22);
        int highlight = 132 - square(x+21) - square(y+35);
        if (highlight < 0) highlight=0;
        int red = 189+d*3/4+rim;
        return rgb(red > 255 ? 255 : red, 52+d+highlight/3+rim,
                   10+square(d)/214+highlight+rim);
    }

    // Surface coordinates on the rotating head. Inverse yaw and pitch
    // keep the eyes, blush and mouth on the sphere as the head turns.
    uint16_t face(int x, int y, int z, uint16_t base) const {
        int c = 64 - square(yaw)/128;
        int u = (c*x - yaw*z)/64;
        int v = y - pitch*(yaw*x+c*z)/4096;
        int dx = (u<0?-u:u) - 24;
        int dy = v+4;
        const uint16_t ink = rgb(50,23,34);
        if (square(dx)*2 + square(dy-15)*7 < 205)
            return rgb(255,97+z/2,86);
        int h = 12-blink;
        if (square(dx)*square(h) + square(dy)*81 <= 81*square(h)) {
            if (blink < 5 && square(dx+2)+square(dy+5)<13)
                return rgb(255,255,237);
            return dy>4 ? rgb(94,41,32) : ink;
        }
        if (mode==Mode::Listening && square(dx)+square(dy+21)<20) return ink;
        if (mode==Mode::Thinking && square(u-3)+square(v-17)<17) return ink;
        if (mode!=Mode::Thinking && u>=-11 && u<=11) {
            int edge = 15 - u*u/25;
            if (v >= edge && v <= edge+3+mouth*(121-u*u)/121)
                return (mouth>6 && v>edge+mouth-4) ? rgb(255,126,115) : ink;
        }
        return base;
    }

    // Orthographic ray intersections with ellipsoids, drawn back-to-front.
    // Basis components are Q6. No floating point, heap or depth buffer.
    void ball(int cx, int cy, int rx, int ry, Material mat, int a=64, int b=0) {
        int span = rx>ry?rx:ry;
        for (int j=-span; j<=span; ++j) {
            int sy=cy+j;
            if (sy<0 || sy>=96) continue;
            for (int i=-span; i<=span; ++i) {
                int sx=cx+i;
                if (sx<0 || sx>=96) continue;
                int x=(a*i+b*j)/rx, y=(a*j-b*i)/ry;
                int q=4096-x*x-y*y;
                if (q<0) continue;
                int z=root(q);
                uint16_t color=pigment(mat,x,y,z);
                out[sy*96+sx]=mat==Skin?face(x,y,z,color):color;
            }
        }
    }

    void draw(uint32_t ms) {
        int bob = wave(ms,1600)*3/64;
        int cy = 49+bob;
        int cx = 47;
        int lean = yaw/5;
        for(int y=0; y<96; ++y) {
            uint16_t color=rgb(9,17+y/8,31+y/7);
            for(int x=0; x<96; ++x) out[y*96+x]=color;
        }
        ball(cx,89,22+bob,3,Shade);
        for(int side=-1; side<=1; side+=2) {
            ball(cx+side*11,cy+30,8,6,Foot);
            ball(cx+side*11,cy+28,8,6,Peach);
        }
        ball(cx,cy+16,22,17,Peach);
        ball(cx,cy+20,20,8,Mint);
        ball(cx+lean,cy+26,3,3,Seed);
        if (mode==Mode::Listening) ball(cx,cy-1,37,27,Mint);
        ball(cx,cy,32,26,Skin);
        for(int side=-1; side<=1; side+=2) {
            int lift = mode==Mode::Listening ? 9 : 0;
            if (mode==Mode::Speaking) lift = mouth/2;
            if (mode==Mode::Thinking && side==1) lift=13;
            ball(cx+side*(lift>7?31:27),cy+18-lift,7,8,Peach,60,22*side);
            if (mode==Mode::Listening)
                ball(cx+35*side,cy-1,5,11,Mint);
            if (mode==Mode::Speaking || mode==Mode::Listening) {
                for(int i=0;i<2;++i) {
                    int scale=(wave(ms+i*160,800)+64)/16;
                    ball(cx+side*((mode==Mode::Listening?43:38)+i*3),
                         cy-1,1,2+scale+(i?0:3),
                         mode==Mode::Speaking?Flame:Mint);
                }
            }
        }
        // A pair of waxy leaves with the stem anchored at the crown.
        ball(cx+lean,cy-25,2,8,Leaf,63,8);
        ball(cx+lean-8,cy-31,11,5,Leaf,57,29+bob);
        ball(cx+lean+10,cy-33,14,7,Leaf,55,-33+bob);
        if (mode==Mode::Thinking) {
            for(int i=0;i<3;++i)
                ball(72+i*7,19-i*3,2,2,((ms%1200)/400==unsigned(i))?Seed:Mint);
        }
    }
};
} // namespace detail

// out is a caller-owned array of 96*96 host-order RGB565 pixels.
// level is speech amplitude from 0 (closed smile) to 255 (open mouth).
inline void render(uint16_t *out, Mode mode, uint32_t ms, uint8_t level) {
    int yaw=detail::wave(ms,3200)/4;
    int pitch=detail::wave(ms+400,1600)/18;
    if (mode==Mode::Listening) yaw=detail::wave(ms,1600)/7-16;
    if (mode==Mode::Thinking) { yaw=20+yaw/2; pitch=-13; }
    if (mode==Mode::Speaking) pitch+=level/64;
    unsigned phase=ms%3200;
    int blink = phase>=1200 && phase<1400 ? 10 : 0;
    detail::Scene scene={out,mode,yaw,pitch,blink,mode==Mode::Speaking?level*13/255:0};
    scene.draw(ms);
}

} // namespace sprout3d
