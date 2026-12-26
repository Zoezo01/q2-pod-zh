/*
 * V1.39 soc_msc.ko, sdhci_ingenic_remove from 0x280, the call of
 * sdhci_free_host. Stock leaves the host it frees on manual_list, where the
 * next probe's list_add writes, and reads its pdata after the free. Read the
 * card's GPIOs and take the host off the list first. MSC1 alone is on it: the
 * others' list words are zero.
 */
.set noreorder
.set noat
.text
.globl free_hi
    lw    $3, 0x210($16)            /* pdata */
    lw    $3, 0x28($3)              /* its card_gpio, which devres holds until remove returns */
    lw    $5, 0x214($16)            /* list.next */
    sw    $3, 0x14($sp)
    beqz  $5, free
    lw    $6, 0x218($16)            /* list.prev */
    sw    $6, 4($5)
    sw    $5, 0($6)
free:
    jalr  $2                        /* sdhci_free_host(host) */
    move  $4, $16
    sw    $zero, 0x50($17)          /* platform_set_drvdata(pdev, NULL) */
    lw    $16, 0x14($sp)
    addiu $17, $16, 16              /* rst, wp, pwr, cd: a halfword number every 4 bytes */
each:
    lh    $4, 0($16)
    sltiu $2, $4, 0x200             /* gpio_is_valid */
    beqz  $2, next
free_hi:
    lui   $2, 0                     /* gpio_free */
    addiu $2, $2, 0
    jalr  $2
    nop
next:
    addiu $16, $16, 4
    bne   $16, $17, each
    nop
    b     . + 0x30                  /* stock's epilogue, 0x30c */
    nop
