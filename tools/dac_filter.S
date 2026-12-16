/*
 * V1.39 codec_cs43131.ko, dac_set_filter. Both callers (ioctl and DAC
 * initialization) hold ioctl_mutex. The module loader fills in the four
 * address pairs below. Keep the filter across power cycles, as stock does.
 *
 * CS43131 DS1155F2 §5.9: change NOS only with both PCM channels soft
 * muted on every chip. Both stock init tables set 0x90003 to 0xa0 (soft
 * ramp only) and leave it there. The separate jack mute stays untouched.
 */
.set noreorder
.set noat
.text
.globl state, delay, filters, writer
    addiu $sp, $sp, -56
    sw    $ra, 44($sp)
    sw    $16, 40($sp)
    sw    $17, 36($sp)
    sw    $18, 32($sp)
    sw    $20, 24($sp)
    sw    $21, 20($sp)
    sw    $22, 16($sp)
state:
    lui   $16, 0                    /* .bss */
    addiu $16, $16, 0
    sltiu $17, $4, 5
    movn  $17, $4, $17              /* guard the table even on the init path */
    lbu   $2, 0x62($16)             /* dac_power */
    li    $3, 2
    bne   $2, $3, save
    lbu   $2, 0x61($16)             /* mclk_enable */
    beqz  $2, save
    lbu   $18, 0x56($16)            /* gloal_filter */
    or    $18, $18, $17
    andi  $18, $18, 4               /* entering, leaving or restoring NOS */
    beqz  $18, change
    li    $20, 0x03a3
    bal   all
    nop
    bnez  $22, release              /* couldn't mute all four, leave filter alone */
    movn  $17, $3, $22              /* retain the old selection on mute failure */
delay:
    lui   $25, 0                    /* msleep */
    addiu $25, $25, 0
    jalr  $25
    li    $4, 150
change:
filters:
    lui   $2, 0                     /* .rodata + 0x80, stock's five filter bytes */
    addiu $2, $2, 0x80
    addu  $2, $2, $17
    bal   all
    lbu   $20, 0($2)
    beqz  $18, save
    nop
    movn  $17, $18, $22            /* partial switch: treat as NOS until all chips leave it */
release:
    bal   all
    li    $20, 0x03a0
save:
    sb    $17, 0x56($16)
    lw    $22, 16($sp)
    lw    $21, 20($sp)
    lw    $20, 24($sp)
    lw    $18, 32($sp)
    lw    $17, 36($sp)
    lw    $16, 40($sp)
    lw    $ra, 44($sp)
    jr    $ra
    addiu $sp, $sp, 56

/* s4 packs the register offset above 0x90000 and the byte to write. The stock helper
 * returns the transfer count in v0 (one on success) after its retries. */
all:
    sw    $ra, 48($sp)
    li    $21, 0x33303231          /* stock order 31, 32, 30, 33 */
    move  $22, $zero
writer:
    lui   $25, 0                    /* .text + cs43131_i2c_write.part.0 */
    addiu $25, $25, 0x2e8
    andi  $4, $21, 0xff
    lui   $5, 9
    srl   $6, $20, 8
    or    $5, $5, $6
    jalr  $25
    andi  $6, $20, 0xff
    xori  $2, $2, 1
    or    $22, $22, $2
    srl   $21, $21, 8
    bnez  $21, writer
    lw    $ra, 48($sp)
    jr    $ra
    lbu   $3, 0x56($16)
