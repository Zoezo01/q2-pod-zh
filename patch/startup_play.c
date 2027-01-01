/* q2startup FILE: S90play's silent startup clip. FFmpeg turns the 376x320 picture clockwise
 * and drops its last column. Present each BGRA frame on the monotonic clock, panning in the
 * other framebuffer page as demo does. No MIPS sysroot: glibc 2.28 with MIPS o32 constants. */
#define FFMPEG "/usr/bin/ffmpeg"
#define APP_UID 1000 /* tools/build.py's: the card apps' user */
#define FRAME_MS 40  /* 25 fps */
#define W 320        /* /dev/fb0: 320 x 375, 32 bpp, red at bit 16, two pages */
#define H 375

struct timespec {
    long sec, nsec;
};
int open(const char *, int, ...), close(int), read(int, void *, unsigned),
    ioctl(int, unsigned, ...);
int fork(void), execv(const char *, const char *const *), waitpid(int, int *, int);
int dup2(int, int), pipe2(int *, int), fcntl(int, int, ...), usleep(unsigned),
    clock_gettime(int, struct timespec *);
void *mmap(void *, unsigned, int, int, int, long), *malloc(unsigned),
    *memcpy(void *, const void *, unsigned);
int getpid(void), getppid(void), prctl(int, ...);
int setgroups(unsigned, const unsigned *), setgid(unsigned), setuid(unsigned);
void _exit(int) __attribute__((noreturn));

#define O_RDWR 2
#define O_CLOEXEC 0x80000
#define SIGKILL 9
#define PR_SET_PDEATHSIG 1
#define F_SETFD 2
#define FBIOGET_VSCREENINFO 0x4600
#define FBIOGET_FSCREENINFO 0x4602
#define FBIOPAN_DISPLAY 0x4606

static long long now_ms(void) {
    struct timespec t;
    clock_gettime(1, &t); /* CLOCK_MONOTONIC */
    return t.sec * 1000LL + t.nsec / 1000000;
}

int main(int argc, char **argv) {
    if (argc < 2) return 2;
    unsigned var[40], fix[17];
    int fb = open("/dev/fb0", O_RDWR | O_CLOEXEC), p[2];
    if (fb < 0 || ioctl(fb, FBIOGET_VSCREENINFO, var) || ioctl(fb, FBIOGET_FSCREENINFO, fix))
        return 1;
    unsigned line = fix[11], row = W * 4, size = row * H, y0 = var[5], back = y0 ? 0 : H;
    int one = var[3] < 2 * H; /* a single page: every frame goes on it, unpanned */
    if (one) back = 0;
    /* anything but the Q2's xres, yres, bpp and red offset: no drawing, so the first frame stays */
    if (var[0] != W || var[1] != H || var[3] < H || var[4] || (y0 && (one || y0 != H)) ||
        var[6] != 32 || var[8] != 16 || row > line || line > fix[5] / (one ? H : 2 * H))
        return 1;
    unsigned char *mem = mmap(0, fix[5], 3, 1, fb, 0), *frame = malloc(size);
    if (mem == (void *)-1 || !frame || pipe2(p, O_CLOEXEC)) return 1;
    int parent = getpid(), pid = fork();
    if (pid < 0) return 1;
    if (!pid) {
        /* The clip is anyone's file, and ffmpeg needs only to read it and to write the pipe: it
         * isn't root, or doesn't run. Before prctl, as the kernel forgets the death signal when the
         * user changes. */
        if (setgroups(0, 0) || setgid(APP_UID) || setuid(APP_UID)) _exit(126);
        /* S90play can stop us at any point, including between fork and prctl. */
        if (prctl(PR_SET_PDEATHSIG, SIGKILL, 0, 0, 0) || getppid() != parent) _exit(1);
        const char *const args[] = { FFMPEG,
                                     "-nostdin",
                                     "-v",
                                     "quiet",
                                     "-threads",
                                     "1",
                                     "-t",
                                     "5",
                                     "-noautorotate",
                                     "-f",
                                     "mp4",
                                     "-i",
                                     argv[1],
                                     "-map",
                                     "0:v:0",
                                     "-vf",
                                     "transpose=clock,format=bgra,crop=320:375:0:0",
                                     "-r",
                                     "25",
                                     "-frames:v",
                                     "125",
                                     "-f",
                                     "rawvideo",
                                     "pipe:3",
                                     0 };
        if (dup2(p[1], 3) < 0 || fcntl(3, F_SETFD, 0)) _exit(1);
        execv(FFMPEG, args);
        _exit(127);
    }
    close(p[1]);
    long long start = 0; /* the first frame's: ffmpeg's own start is not the clip's time */
    int status, shown = 0;
    for (int due = 0; due < 5000; due += FRAME_MS) {
        unsigned have = 0;
        for (int r; have < size && (r = read(p[0], frame + have, size - have)) > 0;)
            have += (unsigned)r;
        if (have < size) break; /* the clip's end, or a clip ffmpeg can't play */
        if (!due) start = now_ms();
        long long left = start + due - now_ms();
        if (left > 0) usleep((unsigned)left * 1000);
        if (now_ms() - start >= due + FRAME_MS) continue; /* a whole frame late */
        for (unsigned y = 0; y < H; ++y) memcpy(mem + (back + y) * line, frame + y * row, row);
        if (!one) {
            var[5] = back;
            if (ioctl(fb, FBIOPAN_DISPLAY, var)) break;
            back = back ? 0 : H;
        }
        shown = 1;
    }
    close(p[0]);
    if (waitpid(pid, &status, 0) != pid) return 1;
    if (status & 127) return 128 + (status & 127);
    return shown ? status >> 8 : 1;
}
