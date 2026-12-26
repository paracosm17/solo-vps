#!/bin/bash
# Extra NICs terminate on private QEMU streams. Never configure the WAN or management link.
set -euo pipefail
test "$(systemd-detect-virt)" = kvm
test "$PWD" = /run/solo-p3

link() {
    local nic=$1 suffix=$2 v4=$3 v6=$4
    test "$(cat /sys/class/net/"$nic"/address)" = "52:54:00:57:$suffix"
    ip link set "$nic" up
    ip -4 addr replace "$v4/24" dev "$nic"
    ip -6 addr replace "$v6/64" dev "$nic" nodad
}

case "$1" in
probe)
    link enp0s2 20:02 192.0.2.10 2001:db8:3::10
    link enp0s2 20:02 192.0.2.11 2001:db8:3::11
    link enp0s3 21:02 198.51.100.10 2001:db8:4::10
    test "$(sysctl -n net.ipv4.ip_forward)" = 0
    test "$(sysctl -n net.ipv6.conf.all.forwarding)" = 0
    ;;
edge)
    test ! -e /run/docker.sock
    test ! -e /usr/bin/docker
    link enp0s3 20:01 192.0.2.2 2001:db8:3::2
    link enp0s3 20:01 192.0.2.3 2001:db8:3::3
    ;;
prod)
    link enp0s3 21:01 198.51.100.2 2001:db8:4::2
    # Permit only this fixture on the point-to-point links. P2 stays intact.
    allow() {
        local bin=$1
        shift
        "$bin" -w -C INPUT "$@" -j ACCEPT 2>/dev/null || "$bin" -w -I INPUT "$@" -j ACCEPT
    }
    allow iptables -i enp0s2 -s 192.168.247.1 -p tcp --dport 9443:9445
    allow iptables -i enp0s3 -s 198.51.100.10 -p tcp --dport 9443
    allow ip6tables -i enp0s3 -s 2001:db8:4::10 -p tcp --dport 9443
    ;;
seal)
    test "$(cat /sys/class/net/enp0s3/address)" = 52:54:00:57:21:01
    nft -f - <<'EOF'
table inet solo_p3 {
    chain block {
        type filter hook prerouting priority -315; policy accept;
        iifname "enp0s3" tcp dport { 80,443,6001,6002,8000,9443-9446 } counter drop
        iifname "enp0s3" meta nfproto ipv4 udp dport 443 counter drop
        iifname "enp0s3" meta nfproto ipv6 udp dport 443 counter drop
    }
}
EOF
    ;;
*) exit 2 ;;
esac
