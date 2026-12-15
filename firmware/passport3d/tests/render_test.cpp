#include "../../../device/Sprout/sprites.h"
#define SPROUT_HOST_SPRITES
#include "../sprout3d.h"
#include <cassert>
#include <cstdio>
#include <initializer_list>
#include <cstring>

using namespace sprout3d;
static const int N=96*96;
static uint16_t frame[N+2], copyFrame[N], still[4][N];

static void draw(Mode m, uint32_t ms) {
    frame[0]=0x55aa;
    frame[N+1]=0xaa55;
    render(frame+1,m,ms);
    assert(frame[0]==0x55aa && frame[N+1]==0xaa55);
}

static int differences(const uint16_t *a, const uint16_t *b) {
    int n=0;
    for(int i=0;i<N;++i) n+=a[i]!=b[i];
    return n;
}

int main(int argc,char **argv) {
    const Mode modes[]={Mode::Idle,Mode::Listening,Mode::Thinking,Mode::Speaking};
    const int expressions[]={0,21,11,22};
    // Read the original, checked-in art independently of the renderer's
    // scaling logic. Every source bit must map to a 3x3 target block.
    for(int i=0;i<4;++i) {
        for(int f=0;f<16;++f) {
            const uint32_t *bits=sprites[16*expressions[i]+f];
            for(int y=0;y<96;++y) for(int x=0;x<96;++x)
                copyFrame[y*96+x]=(bits[y/3] & (uint32_t(1)<<(x/3))) ? 0xfd05 : 0x0841;
            // Compare both ends of the frame and its next cycle.
            for(int dt: {0,124,2000}) {
                std::memset(frame+1,0xff,sizeof copyFrame);
                draw(modes[i],f*125+dt);
                assert(differences(copyFrame,frame+1)==0);
            }
            // Idle and speaking deliberately share frame zero.
            if(f==3) {
                memcpy(still[i],frame+1,sizeof copyFrame);
                for(int j=0;j<i;++j) assert(differences(still[i],still[j])>35);
            }
        }
        for(unsigned j=0;j<80;++j) {
            uint32_t ms = j==79?UINT32_MAX:j*97;
            draw(modes[i],ms);
            memset(copyFrame,0xff,sizeof copyFrame);
            render(copyFrame,modes[i],ms);
            assert(differences(copyFrame,frame+1)==0);
        }
    }
    std::puts("PASS: 4 modes, 64 exact original frames, timing, guard pixels, 320 deterministic frames");

    if(argc==2) {
        FILE *file=std::fopen(argv[1],"wb");
        if(!file) return 1;
        for(Mode m:modes) for(int i=0;i<16;++i) {
            draw(m,i*125);
            for(int k=1;k<=N;++k) {
                unsigned c=frame[k];
                std::fputc((c>>11)*255/31,file);
                std::fputc(((c>>5)&63)*255/63,file);
                std::fputc((c&31)*255/31,file);
            }
        }
        bool failed=std::ferror(file);
        if(std::fclose(file)!=0 || failed) return 1;
    }
}
