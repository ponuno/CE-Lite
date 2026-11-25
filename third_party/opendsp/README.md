# OpenDSP (vendored)

OpenDSP is an open-source replacement for the Nintendo 3DS DSP firmware used by
libctru's ndsp. It carries its own firmware image, so no `dspfirm.cdc` dump is
needed, and it adds streaming decoders, DSP reverb and delay, and load reporting
on top of the stock ndsp API.

- Upstream: <https://github.com/Cellenseres/OpenDSP>
- Commit: `f115ee7564f1d09a3110bda4bdbd70a8d4cb7a63`
- Version: 1.3.1
- Licence: BSD 2-Clause, see `LICENSE`

## Contents

```
include/opendsp.h          core API: init, capabilities, stats, load
include/opendsp/audio.h    streaming decoders (WAV, AAC, MP3, Vorbis, Opus, MSU-1)
include/opendsp/effects.h  reverb and delay on the two aux buses
include/opendsp/aac.h      manual AAC decoding
include/opendsp/mp3.h      manual MP3 decoding
include/opendsp/msu1.h     MSU-1 PCM packs
lib/libopendsp.a           prebuilt for ARMv6K, hard float
```

## Rebuilding

The library is built from upstream source, not patched here:

```sh
git clone https://github.com/Cellenseres/OpenDSP.git
cd OpenDSP
DEVKITPRO=/c/devkitPro make -C library
cp library/lib/libopendsp.a        <repo>/third_party/opendsp/lib/
cp library/include/opendsp.h       <repo>/third_party/opendsp/include/
cp -r library/include/opendsp      <repo>/third_party/opendsp/include/
```

`platform/fnvload/Makefile` adds `-I../../third_party/opendsp/include` and links
`libopendsp.a` directly, so no portlibs install is needed.

## Emulator caveat

Azahar has no DSP firmware. `opendspInit` loads its own image and reports
success, but the capabilities come back without `OPENDSP_CAP_FIRMWARE` and the
next DSP command blocks the emulated CPU. `audio_init` detects this and shuts
the service down; `fnv/audio.txt` containing `off` skips audio entirely. See
`docs/AUDIO.md` §7.1.
