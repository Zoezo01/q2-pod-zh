/* V1.39 bluealsa-aplay. The phone can stop sending PCM while still connected.
 * Mute before the idle close takes the DAC's clock away. Keep the control fd
 * until the PCM is ready again, so release doesn't need another open.
 * demo starts one process per output with one address (bt_usb_output).
 * The first unmute and the final power-off belong to bluetoothrecv_page. */
.set noreorder
.set noat
.text

/* /dev/shanling_dac, as in mclSetMute. Linux o32 reports errors in a3. */
.macro mute value
    li    $v0, \value
    sw    $v0, 0($sp)
    move  $a2, $sp
    li    $a1, 0xc0044d1f
1:  li    $v0, 4054             /* ioctl */
    syscall
    beqz  $a3, 2f
    li    $v1, 4
    beq   $v0, $v1, 1b         /* EINTR */
    nop
2:
.endm

/* 0x406948, only when poll timed out with a PCM open. */
.globl idle
idle:
    addiu $sp, $sp, -24
    sw    $ra, 20($sp)
    lui   $a0, 0x42
    lw    $a0, -26148($a0)     /* -D, as at 0x406b28 */
    lui   $a1, %hi(jack)
    jal   0x4096d0             /* strcmp */
    addiu $a1, $a1, %lo(jack)
    bnez  $v0, close_pcm
    lui   $a0, %hi(dac)
    addiu $a0, $a0, %lo(dac)
    li    $a1, 2               /* O_RDWR */
    li    $v0, 4005            /* open */
    syscall
    bnez  $a3, close_pcm
    move  $a0, $v0
    mute  1
    bnez  $a3, failed
    lui   $v0, %hi(held)
    sw    $a0, %lo(held)($v0)
close_pcm:
    lw    $ra, 20($sp)
    addiu $sp, $sp, 24
    j     0x409020             /* snd_pcm_close */
    lw    $a0, 320($s7)
failed:
    li    $v0, 4006            /* close */
    syscall
    b     close_pcm
    nop

/* 0x406b88, past snd_pcm_open, hw_params and prepare. A failed open retries
 * in stock without coming here. Stock starts playback at a full buffer
 * (rounded down to periods, 0x4058c0). Start it on silence so the driver's
 * 100 ms release covers the trigger and leaves the first samples intact. */
.globl ready
ready:
    addiu $sp, $sp, -24
    sw    $ra, 20($sp)
    jal   0x4092d0             /* snd_pcm_get_params */
    nop
    lui   $v1, %hi(held)
    lw    $a0, %lo(held)($v1)
    bltz  $a0, done            /* first play, USB or no mute */
    sw    $v0, 16($sp)
    bnez  $v0, release
    lw    $v0, 24+508($sp)     /* bytes per sample */
    sltiu $v0, $v0, 2          /* U8 isn't silent at zero */
    bnez  $v0, release
    lw    $a0, 320($s7)
    jal   0x409060             /* snd_pcm_frames_to_bytes */
    lw    $a1, 24+524($sp)     /* negotiated buffer in frames */
    li    $v1, SILENCE_BYTES
    addiu $v0, $v0, -1
    sltu  $v0, $v0, $v1
    beqz  $v0, release
    lui   $a1, %hi(silence)
    addiu $a1, $a1, %lo(silence)
    lw    $a0, 320($s7)
    jal   0x4093a0             /* snd_pcm_writei */
    lw    $a2, 24+524($sp)
release:
    lui   $v0, %hi(held)
    lw    $a0, %lo(held)($v0)
    li    $v1, -1
    sw    $v1, %lo(held)($v0)
    mute  0
    li    $v0, 4006            /* close */
    syscall
done:
    lw    $ra, 20($sp)
    lw    $v0, 16($sp)
    jr    $ra
    addiu $sp, $sp, 24

.align 2
jack: .asciz "plug:hw:0"
dac:  .asciz "/dev/shanling_dac"

/* In the program's writable LOAD, as this code's own isn't. */
held = STATE                   /* the DAC's descriptor, -1 at first */
silence = STATE + 16           /* its zero-filled tail */
