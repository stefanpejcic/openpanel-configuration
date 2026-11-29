#!/bin/sh
# docker-socket-proxy v0.6.0 entrypoint plus one OpenPanel step, mounted over the image's own copy
# docker-proxy holds the podman socket, so exec into it has to be refused however the container is addressed:
# by name, by ID and by any prefix of the ID. This writes that list, haproxy.cfg.template denies what is on it
set -e

# Raise default nofile limit for HAProxy v3
ulimit -n 10000 2>/dev/null || true

if [ -z "$BIND_CONFIG" ]; then
	# Normalize the input for DISABLE_IPV6 to lowercase
	DISABLE_IPV6_LOWER=$(echo "$DISABLE_IPV6" | tr '[:upper:]' '[:lower:]')

	# Check for different representations of 'true' and set BIND_CONFIG
	case "$DISABLE_IPV6_LOWER" in
	    1|true|yes)
		BIND_CONFIG=":2375"
		;;
	    *)
		BIND_CONFIG="[::]:2375 v4v6"
		;;
	esac
fi

# OpenPanel: the runtime mounts hosts, hostname and resolv.conf from a directory named after the container ID
# no ID, or more than one, and the proxy doesn't start
SELF_ID=$(sed -n 's|.*containers/\([0-9a-f]\{64\}\)/.*|\1|p' /proc/self/mountinfo | sort -u)
if [ "$(printf '%s' "$SELF_ID" | wc -c)" -ne 64 ]; then
	echo "docker-proxy: could not read this container's ID from /proc/self/mountinfo, not starting" >&2
	exit 1
fi
{
	echo docker-proxy
	i=1
	while [ "$i" -le 64 ]; do
		printf '%s\n' "$SELF_ID" | cut -c "1-$i"
		i=$((i + 1))
	done
} > /tmp/self-refs.lst

# Process the HAProxy configuration template using sed
sed "s|\${BIND_CONFIG}|$BIND_CONFIG|g" /usr/local/etc/haproxy/haproxy.cfg.template > /tmp/haproxy.cfg

# first arg is `-f` or `--some-option`
if [ "${1#-}" != "$1" ]; then
	set -- haproxy "$@"
fi

if [ "$1" = 'haproxy' ]; then
	shift # "haproxy"
	# if the user wants "haproxy", let's add a couple useful flags
	#   -W  -- "master-worker mode" (similar to the old "haproxy-systemd-wrapper"; allows for reload via "SIGUSR2")
	#   -db -- disables background mode
	set -- haproxy -W -db "$@"
fi

exec "$@"
