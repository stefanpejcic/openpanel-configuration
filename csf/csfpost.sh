#!/bin/bash
# CSF flushes iptables on reload, netavark's container rules get wiped when it keeps them there. With nftables they are in its own
# table that csf doesn't touch, and podman network reload can leave containers without a network (podman 6.1: "IPAM error: requested ip address is already allocated")
nft list table inet netavark >/dev/null 2>&1 || podman network reload --all
# podman+ also matches bridges created after this runs (at boot CSF starts before the containers);
# -C first so repeated reloads don't stack duplicate rules
for rule in "INPUT -i podman+" "OUTPUT -o podman+" "FORWARD -i podman+" "FORWARD -o podman+"; do
  # shellcheck disable=SC2086
  iptables -C $rule -j ACCEPT 2>/dev/null || iptables -I $rule -j ACCEPT
done
# csf only hooks its allow and deny lists into INPUT, published container ports are DNATed and pass through FORWARD,
# so an IP lfd blocked could still reach mail, FTP, DNS, the panel and phpMyAdmin (#1466). Has to stay above the ACCEPT rules.
for ipt in iptables ip6tables; do
  $ipt -S LOCALINPUT >/dev/null 2>&1 || continue
  while $ipt -D FORWARD ! -i podman+ -o podman+ -j LOCALINPUT 2>/dev/null; do :; done
  $ipt -I FORWARD 1 ! -i podman+ -o podman+ -j LOCALINPUT
done
# csf's TCP_IN and UDP_IN only filter INPUT, published container ports are DNATed and pass through FORWARD, so a port taken
# out of TCP_IN stayed open (#1466). New connections to a published port are dropped unless the port they were sent to is
# in TCP_IN or UDP_IN. Stays below the LOCALINPUT jump, so csf.allow IPs still reach every port, the same as on the host.
op_tcp_in=$(sed -n 's/^TCP_IN = "\(.*\)"/\1/p' /etc/csf/csf.conf | tr ',' ' ')
op_udp_in=$(sed -n 's/^UDP_IN = "\(.*\)"/\1/p' /etc/csf/csf.conf | tr ',' ' ')
while iptables -D FORWARD ! -i podman+ -o podman+ -m conntrack --ctstate NEW -j OP_PUBLISHED 2>/dev/null; do :; done
if [ -n "$op_tcp_in" ]; then
  iptables -N OP_PUBLISHED 2>/dev/null || iptables -F OP_PUBLISHED
  for p in $op_tcp_in; do iptables -A OP_PUBLISHED -p tcp -m conntrack --ctstate DNAT --ctorigdstport "$p" -j RETURN; done
  for p in $op_udp_in; do iptables -A OP_PUBLISHED -p udp -m conntrack --ctstate DNAT --ctorigdstport "$p" -j RETURN; done
  iptables -A OP_PUBLISHED -m conntrack --ctstate DNAT -j DROP
  iptables -I FORWARD 1 ! -i podman+ -o podman+ -m conntrack --ctstate NEW -j OP_PUBLISHED
  if iptables -S LOCALINPUT >/dev/null 2>&1; then
    while iptables -D FORWARD ! -i podman+ -o podman+ -j LOCALINPUT 2>/dev/null; do :; done
    iptables -I FORWARD 1 ! -i podman+ -o podman+ -j LOCALINPUT
  fi
fi
