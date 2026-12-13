set -eu
cd /root/.nai-bridge
chmod 600 host_ed25519 authorized_keys
mkdir -p /run/sshd
if ! ss -ltn | grep -q '127.0.0.1:2223 '; then
  cat > sshd_config <<'CONFIG'
Port 2223
ListenAddress 127.0.0.1
HostKey /root/.nai-bridge/host_ed25519
AuthorizedKeysFile /root/.nai-bridge/authorized_keys
AuthenticationMethods publickey
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
MaxStartups 64:30:128
MaxSessions 64
PidFile /root/.nai-bridge/sshd.pid
Subsystem sftp internal-sftp
CONFIG
  /usr/sbin/sshd -f /root/.nai-bridge/sshd_config
fi
exec sleep infinity
