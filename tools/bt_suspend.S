/*
 * BlueALSA on Q2 V1.39. Pause leaves the player's PCM open. Let the existing
 * five-second keep-alive release a paused A2DP source, then acquire it on Play.
 * See docs/internals.md#bluetooth-keep-alive. Each jump keeps its stock delay slot.
 */
.set noreorder
.set noat
.text
/* The controller keeps the PCM in s1. Only the main A2DP source PCM
 * (transport + 448) owns playback. Leave the reverse channel alone. */
.macro source other
    lw    $8, 0($17)
    lhu   $9, 28($8)
    addiu $10, $zero, 1
    bne   $9, $10, \other
    addiu $9, $8, 448
    bne   $9, $17, \other
    nop
.endm

/* Queue a fresh check before stock clears active. A previous timeout
 * can then see either an active PCM or the queued request. */
.globl arm
arm:
    source 1f
    jal   0x40c5c4          /* ba_transport_stop_if_no_clients, manager command 2 */
    move  $4, $8
1:  jal   0x40ca40          /* ba_transport_pcm_pause */
    move  $4, $17
    j     0x40df5c
    nop

/* The manager holds the PCM and Bluetooth locks. s0 is the transport,
 * s1 the playback fd and v0 is -1. Keep the backchannel check at
 * 0x40bf80, which expects -1 in s1 for both the fd and next poll. */
.globl idle
idle:
    beq   $17, $2, 2f       /* closed PCM follows stock */
    lbu   $9, 488($16)
    bnez  $9, 3f            /* resumed or reopened */
    lw    $9, 64($16)
    beq   $9, $2, 3f        /* already released */
    addiu $4, $sp, 24
    addiu $5, $zero, 1
    jal   0x430780          /* poll(manager pipe, 1, 0) for a newer request */
    move  $6, $zero
    bnez  $2, 3f
    addiu $17, $zero, -1
2:  j     0x40bf80
    nop
3:  j     0x40bf14
    nop

/* Set active before acquiring. Either the manager sees active under its
 * BT mutex, or Acquire waits on t->stopped for release. Do not wait for
 * the encoder here. This GLib callback dispatches its Active event too. */
.globl wake
wake:
    source 4f
    lbu   $9, 40($17)
    bnez  $9, 4f
    lw    $9, 36($17)
    bltz  $9, 4f            /* already closed */
    move  $4, $8
    jal   0x40cde0          /* ba_transport_acquire reuses a held socket */
    sb    $10, 40($17)
    bltz  $2, 5f
    nop
4:  jal   0x40ca6c          /* stock PCM resume */
    move  $4, $17
    j     0x40df48
    nop
5:  j     0x40df8c          /* reply with an error so Resume can retry */
    sb    $zero, 40($17)

/* A paused source cannot drain its FIFO. Acknowledge Drain without
 * waiting on an encoder the manager can cancel. Pause already starts the fill. */
.globl drain
drain:
    source 6f
    lbu   $9, 40($17)
    beqz  $9, 7f
    nop
6:  jal   0x40ca9c
    move  $4, $17
7:  j     0x40df08
    nop

/* ba_transport_acquire's socket reuse path, after waiting for any stop.
 * If Release failed the old socket can remain Active without an encoder.
 * Resume and a new Open both need an encoder in that case. Fresh
 * acquisitions get their own Active event from BlueZ. */
.globl reuse
reuse:
    jal   0x430380          /* stock pthread_mutex_unlock(&t->bt_fd_mtx) */
    nop
    lhu   $8, 28($16)
    addiu $9, $zero, 1
    bne   $8, $9, 8f
    lw    $8, 660($16)
    bgez  $8, 8f
    lui   $8, 0x44
    lw    $8, 5612($8)      /* config.main_thread marks an absent worker */
    lw    $9, 136($16)      /* encoder */
    bne   $8, $9, 8f
    lw    $9, 264($16)      /* decoder */
    bne   $8, $9, 8f
    lw    $8, 412($16)
    addiu $9, $zero, 2
    bne   $8, $9, 8f
    nop
    jal   0x40cca0          /* ba_transport_start */
    move  $4, $16
    movn  $18, $2, $2       /* propagate failure in place of the fd */
8:  j     0x40ce44
    nop

/* A Release reply can precede its Idle event. For a source already
 * stopping or stopped, a second cancellation can outlive the next
 * Active event and tear down the new worker. */
.globl state_idle
state_idle:
    lhu   $8, 28($4)
    addiu $9, $zero, 1
    bne   $8, $9, 9f
    lw    $8, 660($4)
    bgez  $8, 9f
    lbu   $8, 400($4)
    bnez  $8, 10f
    lui   $8, 0x44
    lw    $8, 5612($8)      /* config.main_thread marks an absent worker */
    lw    $9, 136($4)
    bne   $8, $9, 9f
    lw    $9, 264($4)
    beq   $8, $9, 10f
    nop
9:  j     0x40c584          /* stock ba_transport_stop */
    nop
10: jr    $31
    move  $2, $zero
