/* V1.39 soc_aic.ko. Offsets are in .text. Keep stock's clock lookup,
 * rate selection and error for a missing direction. The module loader
 * supplies the addresses at the lui/addiu pairs. */
.set noreorder
.set noat
.text

.org 0x540
    addiu $sp, $sp, -32
    sw    $ra, 28($sp)
    lw    $2, 4($5)                 /* dai->id */
    lw    $4, 48($4)                /* playback 0, capture 1 */
    sll   $2, $2, 8
    sll   $4, $4, 2
    subu  $4, $2, $4
    lui   $3, 0                     /* aic_datas */
    addiu $3, $3, 0
    addu  $2, $2, $3
    addu  $3, $4, $3
    lw    $4, 212($2)               /* gate_clk */
    bal   release
    sw    $3, 24($sp)
    lw    $3, 24($sp)
    b     drop
    lw    $4, 220($3)               /* tx_clk (+220) or rx_clk (+216) */

.org 0x59c
release:
    addiu $sp, $sp, -32
    sw    $ra, 28($sp)
.org 0x5a4
drop:                               /* stock clk_disable + clk_unprepare and return */

/* Both paths in aic_startup arrive with the direction clock in s2,
 * aic_datas in s0 and the byte offset in s3. Only a successful startup
 * gets a shutdown. Unwind the first clock if taking the gate fails. */
.org 0x1410
start:
    addu  $16, $16, $19
    bal   acquire
    move  $4, $18
    bnez  $2, done
    nop
    bal   acquire
    lw    $4, 212($16)
    beqz  $2, done
    move  $16, $2
    bal   release
    move  $4, $18
    move  $2, $16
.org 0x1448
done:                               /* stock epilogue, also used by -ENODEV */

.org 0x1464
.globl prepare, enable, undo
acquire:
    move  $17, $ra
    move  $19, $4
prepare:
    lui   $25, 0
    addiu $25, $25, 0
    jalr  $25
    nop
    bnez  $2, back
    move  $4, $19
enable:
    lui   $25, 0
    addiu $25, $25, 0
    jalr  $25
    nop
    bnez  $2, undo
    sw    $2, 16($sp)               /* keep the error across clk_unprepare */
back:
    jr    $17
    nop
.org 0x14a8                         /* stock clk_set_rate */

.org 0x14c4                         /* after stock's playback rate change */
    b     start
    nop
undo:
    lui   $25, 0
    addiu $25, $25, 0
    jalr  $25
    move  $4, $19
    jr    $17
    lw    $2, 16($sp)
.org 0x1504                         /* stock capture path */
