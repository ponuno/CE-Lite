#!/bin/bash
# once, in WSL Ubuntu: the ARM cross compiler, qemu user-mode and gdb
set -e
sudo apt-get update
sudo apt-get install -y gcc-arm-linux-gnueabihf binutils-arm-linux-gnueabihf qemu-user gdb-multiarch python3
echo "setup ok"
