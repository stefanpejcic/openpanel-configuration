#!/bin/bash
# Allow podman inter-container traffic on the OpenPanel network.
iptables -I FORWARD -s 172.20.0.0/24 -d 172.20.0.0/24 -j ACCEPT

# published-port return traffic (e.g. 127.0.0.1:3306 host -> container) if needed:
iptables -I FORWARD -d 172.20.0.0/24 -m state --state ESTABLISHED,RELATED -j ACCEPT

iptables -I FORWARD 1 -o podman1 -j ACCEPT
iptables -I FORWARD 1 -i podman1 -j ACCEPT
