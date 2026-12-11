#!/bin/bash
# runs at boot from openpanel-zswap.service, opencli then lets accounts swap into zswap with writeback off so nothing of theirs reaches the disk

Z=/sys/module/zswap/parameters
[ -w "$Z/enabled" ] || { echo "zswap is not available in this kernel."; exit 0; }
[ -n "$(swapon --noheadings 2>/dev/null)" ] || { echo "No swap device, zswap needs one for its slots."; exit 0; }

# tune with: systemctl edit openpanel-zswap
for c in ${ZSWAP_COMPRESSOR:-lz4 zstd}; do
    modprobe -q "$c" 2>/dev/null
    echo "$c" > "$Z/compressor" 2>/dev/null && break
done
echo "${ZSWAP_MAX_POOL_PERCENT:-20}" > "$Z/max_pool_percent"
echo Y > "$Z/enabled"
echo "zswap enabled, compressor $(cat "$Z/compressor"), pool up to $(cat "$Z/max_pool_percent")% of RAM"
exit 0
