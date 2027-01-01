/* Home's and Cover Flow's carousel: the wheel's step and the one glide both run. */
#include "navigation.h"
extern int coverflow_jump(widget_t *w, int from, int dir, unsigned *letter),
    coverflow_bounded(widget_t *w), coverflow_slide(widget_t *w);
extern float coverflow_follow(float k);
extern int coverflow_follow_aim(int d, int tau, int elapsed);

static struct {
    unsigned last_home;
    int home_dir;
} ca __attribute__((section(".scratch")));

#define HOME_FAST_WINDOW_MS 200

static int home_done(void *w, event_t *event) {
    slide_menu_on_scroll_done(w, event);
    /* Stock skips focus restoration when a reversal returns to the original index. */
    widget_set_focused(widget_get_child(w, I(w, SLIDE_INDEX)), 1);
    return 7; /* RET_REMOVE: same one-shot lifetime as stock completion */
}

/* w's one animator, the wheel's and Coverflow's touch's, from the live offset to goal in ms with
 * easing (AWTK's easing_type_t), made on first use; 0 if it cannot be, the move committed at once.
 */
int carousel_glide(widget_t *w, int goal, unsigned ms, int easing) {
    widget_animator_t *a = P(w, SLIDE_ANIMATOR);
    if (pod_value(POD_REDUCE_MOTION)) ms = 0, widget_invalidate_force(w, 0);
    if (a && !ms) { /* ms 0 is the immediate move, also over a glide still running */
        widget_animator_pause(a);
        widget_animator_destroy(a);
        a = (void *)0;
    }
    if (!a) {
        a = ms ? widget_animator_scroll_create(w, ms, 0, easing == EASE_FOLLOW ? 0 : easing)
               : (void *)0;
        if (a && !widget_animator_on(a, EVT_ANIM_END, home_done, w)) {
            widget_animator_destroy(a);
            a = (void *)0;
        }
        P(w, SLIDE_ANIMATOR) = a;
        if (!a) {
            int n = (int)widget_count_children(w),
                stride = slide_menu_item_width(w) + I(w, SLIDE_SPACER);
            int id = n && stride > 0 ? (I(w, SLIDE_INDEX) - goal / stride) % n : 0;
            I(w, SLIDE_OFFSET) = 0;
            slide_menu_set_value(w, id < 0 ? id + n : id);
            widget_set_focused(widget_get_child(w, I(w, SLIDE_INDEX)), 1);
            return 0;
        }
        widget_set_focused(widget_get_child(w, I(w, SLIDE_INDEX)), 0);
    }
    widget_animator_pause(a);
    widget_animator_scroll_set_params(a, I(w, SLIDE_OFFSET), 0, goal, 0);
    if (easing == EASE_FOLLOW) /* ms is its time constant; the distance gives the run's length */
        ms = (unsigned)coverflow_follow_aim(
            goal - I(w, SLIDE_OFFSET), (int)ms,
            P(a, ANIM_EASING) == (void *)coverflow_follow ? I(a, ANIM_ELAPSED) : -1);
    I(a, ANIM_ELAPSED) = I(a, ANIM_START_TIME) = 0;
    I(a, ANIM_DURATION) = ms;
    /* scroll_create's own, so a reused one takes this run's */
    P(a, ANIM_EASING) = easing == EASE_FOLLOW ? (void *)coverflow_follow : easing_get(easing);
    widget_animator_start(a);
    return 1;
}

/* slide_menu_scroll_to's last step: Home's arrows and a swipe's let-go, stock's own glide. */
int ringnav_slide_start(widget_animator_t *a) {
    return pod_value(POD_REDUCE_MOTION) ? carousel_glide(P(a, ANIM_WIDGET), I(a, ANIM_X_TO), 0, 0)
                                        : widget_animator_start(a);
}

void home_step(widget_t *w, int dir, unsigned now, int jump) {
    int n = (int)widget_count_children(w);
    int stride = slide_menu_item_width(w) + I(w, SLIDE_SPACER);
    int fast =
        st.home_surface == w && ca.home_dir == dir && now - ca.last_home <= HOME_FAST_WINDOW_MS;
    void *a = P(w, SLIDE_ANIMATOR);
    int live = I(w, SLIDE_OFFSET);
    int goal = a ? I(a, ANIM_X_TO) : 0;
    /* Reversal discards the unfinished destination and heads to the adjacent card
     * behind the live position. Same-direction ticks extend the intended destination. */
    if (a && (goal - live) * dir > 0) {
        goal = (live / stride) * stride;
        if (dir > 0 ? goal >= live : goal <= live) goal -= dir * stride;
    } else
        goal -= dir * stride;
    unsigned letter = 0;
    int from = (I(w, SLIDE_INDEX) - goal / stride - dir) % n;
    if (from < 0) from += n;
    int steps = jump ? coverflow_jump(w, from, dir, &letter) : 1;
    goal -= dir * stride * (steps - 1);
    int to = I(w, SLIDE_INDEX) - goal / stride;
    if (coverflow_bounded(w) && (to < 0 || to >= n)) {
        goal += dir * stride * steps;
        if (a && (goal - live) * dir < 0) return; /* still arriving at the end */
        I(w, SLIDE_OFFSET) = goal - dir * stride / CF_BOUNCE;
    }
    coverflow_letter(w, letter, now);
    const motion_t *glide =
        &motion_theme()->motion[(coverflow_slide(w) ? MOTION_COVERFLOW_STEP : MOTION_STEP) + fast];
    if (!carousel_glide(w, goal, glide->ms, glide->easing)) {
        st.home_surface = (void *)0;
        return;
    }
    st.home_surface = w;
    ca.last_home = now;
    ca.home_dir = dir;
}
