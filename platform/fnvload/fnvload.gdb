# fnvload.gdb: what to print when the game stops (crash, or plat_fatal).
# Use: arm-none-eabi-gdb -x fnvload.gdb   (connect and attach first, see README)
set pagination off
set confirm off
set print pretty off
break plat_fatal
define report
  echo \n===== stop =====\n
  info symbol $pc
  info symbol $lr
  info registers
  x/8i $pc-16
  bt 25
  x/32wx $sp
end
