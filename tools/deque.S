/* V1.39 libcstl 2.2.0. Read the deque's begin and end in place. Each
 * iterator starts with cur, first, past and a slot in the block map.
 * A slot points to 16 elements. Both ends can sit just past a block. */
.set noreorder
.set noat
.text

/* Count whole blocks, then the signed difference of the two offsets.
 * The offsets are both multiples of the element size. */
.globl deque_size
deque_size:
    lw    $t0, 0x13c($a0)       /* end.slot */
    lw    $t1, 0x120($a0)       /* begin.slot */
    lw    $t2, 0x130($a0)       /* end.cur */
    lw    $t3, 0x134($a0)       /* end.first */
    subu  $v0, $t0, $t1
    lw    $t0, 0x114($a0)       /* begin.cur */
    lw    $t1, 0x118($a0)       /* begin.first */
    subu  $t2, $t2, $t3
    subu  $t0, $t0, $t1
    sll   $v0, $v0, 2           /* 16 elements per 4-byte map slot */
    beq   $t2, $t0, done
    lw    $t1, 0x100($a0)       /* type */
    subu  $t2, $t2, $t0
    lw    $t1, 0($t1)
    div   $zero, $t2, $t1
    mflo  $t2
    addu  $v0, $v0, $t2
done:
    jr    $ra
    nop

/* Split the index before adding begin's offset. The remainder can
 * cross at most one boundary, even when begin is in the spare block. */
.globl deque_at
deque_at:
    lw    $t0, 0x100($a0)
    andi  $t1, $a1, 15
    lw    $t2, 0($t0)
    lw    $t3, 0x114($a0)
    mul   $t1, $t1, $t2
    lw    $t4, 0x118($a0)
    lw    $t5, 0x11c($a0)       /* begin.past */
    srl   $t6, $a1, 4
    lw    $t7, 0x120($a0)
    addu  $t1, $t1, $t3
    sll   $t6, $t6, 2
    sltu  $t2, $t1, $t5
    bnez  $t2, within
    addu  $t7, $t7, $t6
    move  $t4, $t5
    addiu $t7, $t7, 4
within:
    lw    $v0, 0($t7)
    subu  $t1, $t1, $t4
    lw    $t2, 4($t0)           /* type name */
    li    $t3, 0x72616863       /* "char" */
    bne   $t2, $t3, address
    addu  $v0, $v0, $t1
    lhu   $t2, 8($t0)
    li    $t3, 42               /* "*\0" */
    bne   $t2, $t3, address
    nop
    lw    $v0, 0x108($v0)       /* char* alone returns basic_string_c_str */
address:
    jr    $ra
    nop
