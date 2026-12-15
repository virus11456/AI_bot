#include "../sprout3d.h"
#include <cassert>
#include <cstdio>
#include <cstring>

using namespace sprout3d;
static const int N=96*96;
static uint16_t frame[N+2], copyFrame[N], still[4][N];

static void draw(Mode m, uint32_t ms, uint8_t level) {
    frame[0]=0x55aa;
    frame[N+1]=0xaa55;
    render(frame+1,m,ms,level);
    assert(frame[0]==0x55aa && frame[N+1]==0xaa55);
}

static int differences(const uint16_t *a, const uint16_t *b) {
    int n=0;
    for(int i=0;i<N;++i) n+=a[i]!=b[i];
    return n;
}

int main(int argc,char **argv) {
    const Mode modes[]={Mode::Idle,Mode::Listening,Mode::Thinking,Mode::Speaking};
    for(int i=0;i<4;++i) {
        draw(modes[i],0,0);
        memcpy(still[i],frame+1,sizeof copyFrame);
        for(int j=0;j<i;++j) assert(differences(still[i],still[j])>35);
        draw(modes[i],400,0);
        assert(differences(still[i],frame+1)>500);
        for(unsigned j=0;j<80;++j) {
            uint32_t ms = j==79?UINT32_MAX:j*97;
            draw(modes[i],ms,uint8_t(j*17));
            memset(copyFrame,0xff,sizeof copyFrame);
            render(copyFrame,modes[i],ms,uint8_t(j*17));
            assert(differences(copyFrame,frame+1)==0);
        }
    }
    draw(Mode::Speaking,0,255);
    // A change of pitch moves the face even without a moving mouth.
    // Require additional dark pixels in the mouth region, not just motion.
    int openInk=0, closedInk=0;
    for(int y=53;y<68;++y) {
        for(int x=39;x<56;++x) {
            closedInk += (still[3][96*y+x] >> 11) < 12;
            openInk += (frame[1+96*y+x] >> 11) < 12;
        }
    }
    assert(openInk>closedInk+12);
    draw(Mode::Idle,0,255);
    assert(differences(still[0],frame+1)==0);
    std::puts("PASS: 4 states, motion, guard pixels, 320 deterministic frames, mouth response");

    if(argc==2) {
        FILE *file=std::fopen(argv[1],"wb");
        if(!file) return 1;
        const uint8_t envelope[]={15,125,247,75,26,0,192,232,61,89,0,230,171,35,219,0};
        for(Mode m:modes) for(int i=0;i<16;++i) {
            draw(m,i*200,envelope[i]);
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
