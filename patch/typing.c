/* A card input app's typing=1. Keep keys out of files and scope the socket and its queue to a
 * single edit. /run belongs to root, so another card app can't stand in for the keyboard. */
#include "navigation.h"

#define TYPING "/run/q2-typing"
#define SYS_CHMOD 4015 /* o32, as in app_user.c */

static struct {
    widget_t *kb, *edit;
    int fd;
} typing;

void typing_closed(widget_t *kb) {
    if (!typing.kb || kb != typing.kb) return;
    close(typing.fd);
    unlink(TYPING);
    typing.kb = typing.edit = 0;
}

static int listen_keys(widget_t *kb, widget_t *edit) {
    const struct unix_addr addr = { 1, TYPING };
    int fd = socket(1, 1 | 02000000, 0); /* AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC on MIPS */
    if (fd < 0) return 0;
    unlink(TYPING);
    if (bind(fd, &addr, sizeof addr) || cf_syscall(SYS_CHMOD, (long)TYPING, 0600, 0)) {
        close(fd);
        unlink(TYPING);
        return 0;
    }
    typing.kb = kb, typing.edit = edit, typing.fd = fd;
    return 1;
}

/* One byte per datagram. Use the keyboard's own Backspace and Done for the active layout,
 * including any selection and the page's submit handler. Either click can destroy the edit. */
static void type_key(widget_t *kb, widget_t *edit, unsigned key) {
    if (key >= 32 && key <= 126) {
        char s[] = { (char)key, 0 };
        input_method_commit_text(input_method(), s);
    } else if (key == 8 || key == 13) {
        widget_t *panel = widget_lookup(kb, "panel", 1);
        widget_t *page =
            panel ? widget_get_child(panel, widget_get_prop_int(panel, "active", 0)) : 0;
        widget_t *button = page ? widget_lookup(page, key == 8 ? "key:backspace" : "action", 1) : 0;
        if (!button) return;
        unsigned click[12];
        *(volatile unsigned char *)KEY_LOCKOUT = 0;
        stock_dispatch_trampoline(button, pointer_event_init(click, EVT_CLICK, button, 0, 0));
    } else if (key == 27) {
        kb_wheel_exit();
    } else { /* Ctrl-A/E, Ctrl-B/F: Home/End, Left/Right */
        const unsigned *text = widget_get_text(edit);
        int n = text ? (int)wide_len(text) : 0, at = (int)edit_get_cursor(edit);
        at = key == 1 ? 0 : key == 5 ? n : at + (key == 2 ? -1 : 1);
        kb_move_cursor(edit, at < 0 ? 0 : at > n ? n : at);
    }
}

void typing_poll(int on) {
    if (!on && !typing.kb) return;
    widget_t *kb = on && usable() ? window_manager_get_top_window(window_manager()) : 0;
    widget_t *edit = kb && !tk_strcmp(widget_get_type(kb), "keyboard") ? kb_edit() : 0;
    if (kb != typing.kb || edit != typing.edit) typing_closed(typing.kb);
    if (!edit || (!typing.kb && !listen_keys(kb, edit)) || pointer_down()) return;
    /* Let the T9 timer settle an unfinished letter before moving the cursor or typing.
     * Peek only when the timer is live. One key per pass, rechecking focus for the next. */
    unsigned letter = (unsigned)I(kb, KB_LETTER_TIMER);
    unsigned char b[2];
    int n = recv(typing.fd, b, sizeof b, 0x40 | (letter ? 2 : 0)); /* DONTWAIT, PEEK */
    if (n <= 0) return;
    if (letter) {
        timer_modify(letter, 1);
        return;
    }
    unsigned key = b[0];
    if (n != 1 || !((key >= 32 && key <= 126) || key == 1 || key == 2 || key == 5 || key == 6 ||
                    key == 8 || key == 13 || key == 27))
        return;
    kb_end_composition();
    st.last_input = time_now_ms();
    reset_poweroptions_timer(1, 1, 1);
    type_key(kb, edit, key);
}
