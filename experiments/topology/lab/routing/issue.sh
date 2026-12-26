#!/bin/bash
# Run only on the disposable probe, in its private tmpfs directory.
set -euo pipefail
umask 077
test "$PWD" = /run/solo-p3
if ! test -e pebble.json; then
    openssl req -newkey rsa:2048 -nodes -x509 -days 2 -subj /CN=localhost \
        -addext 'subjectAltName=IP:127.0.0.1,DNS:localhost' \
        -keyout localhost.key -out localhost.crt 2>/dev/null
    cat > pebble.json <<'EOF'
{"pebble":{"listenAddress":"127.0.0.1:14000","managementListenAddress":"127.0.0.1:15000",
"certificate":"localhost.crt","privateKey":"localhost.key","httpPort":5002,"tlsPort":5001,
"retryAfter":{"authz":1,"order":1},"certificateValidityPeriod":86400}}
EOF
    systemd-run -q --unit=p3-authority --working-directory="$PWD" /usr/bin/python3 -IB authority.py
    systemd-run -q --unit=p3-pebble --working-directory="$PWD" \
        -E PEBBLE_VA_NOSLEEP=1 -E PEBBLE_AUTHZREUSE=0 -E PEBBLE_WFE_NONCEREJECT=0 \
        /usr/bin/pebble -config pebble.json -dnsserver 127.0.0.1:5053
    curl -qfsS --retry-connrefused --retry 5 --cacert localhost.crt \
        https://127.0.0.1:15000/roots/0 > ca.crt
fi
export REQUESTS_CA_BUNDLE="$PWD/localhost.crt"
for group in origin front; do
    names="proxy.p3.test,via.p3.test,panel.p3.test,hook.p3.test,move.p3.test"
    if test "$group" = origin; then
        names="$names,direct.p3.test,demo.p3.test,*.demo.p3.test"
    fi
    certbot certonly --server https://127.0.0.1:14000/dir --config-dir "$PWD/acme" \
        --work-dir "$PWD/work" --logs-dir "$PWD/logs" --cert-name "$group" \
        --manual --preferred-challenges dns --non-interactive --agree-tos \
        --register-unsafely-without-email --force-renewal -d "$names" \
        --manual-auth-hook "/usr/bin/python3 -IB $PWD/authority.py add" \
        --manual-cleanup-hook "/usr/bin/python3 -IB $PWD/authority.py remove" > "$group.log" 2>&1
    cp "acme/live/$group/fullchain.pem" "$group.crt"
    cp "acme/live/$group/privkey.pem" "$group.key"
    openssl verify -CAfile ca.crt -untrusted "acme/live/$group/chain.pem" "acme/live/$group/cert.pem"
done
test -z "$(find . -name 'txt-*' -print -quit)"
if ! test -e mtls-ready; then
    printf '%s\n' 'extendedKeyUsage=clientAuth' 'basicConstraints=critical,CA:FALSE' \
        'keyUsage=critical,digitalSignature' > client.ext
    for zone in zone foreign; do
        openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=$zone-root" \
            -addext 'basicConstraints=critical,CA:TRUE' -keyout "$zone.ca.key" -out "$zone.ca" 2>/dev/null
        openssl req -newkey rsa:2048 -nodes -subj "/CN=$zone" \
            -keyout "$zone.key" -out "$zone.csr" 2>/dev/null
        openssl x509 -req -in "$zone.csr" -CA "$zone.ca" -CAkey "$zone.ca.key" \
            -extfile client.ext -CAcreateserial -days 1 -out "$zone.crt"
        openssl verify -purpose sslclient -CAfile "$zone.ca" "$zone.crt"
    done
    touch mtls-ready
fi
echo DNS01_OK
