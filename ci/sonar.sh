#!/usr/bin/env bash
# Run only on an isolated, disposable Linux runner. Never contact a shared instance.
# "start" returns at once, the server gets ready during the tests. "scan" waits for it and stops it.
set -euo pipefail
work="$RUNNER_TEMP/sonar"
server=sonarqube-26.12.0.136340
scanner=sonar-scanner-cli-8.5.0.16571
export SONAR_WEB_HOST=127.0.0.1 SONAR_WEB_PORT=19092 SONAR_TELEMETRY_ENABLE=false
export SONAR_USER_HOME="$work/cli"
sonar="$work/$server/bin/linux-x86-64/sonar.sh"
if [[ $1 == start ]]; then
  mkdir "$work"
  download() {
    curl --fail --silent --show-error --location --retry 3 \
      "https://binaries.sonarsource.com/Distribution/$1/$2.zip" -o "$work/$2.zip"
    echo "$3  $work/$2.zip" | sha256sum -c -
    unzip -q "$work/$2.zip" -d "$work"
  }
  download sonarqube "$server" a434efb0be39926f8a50d0c06180e9746eb532f48a3e1077434ed0564b8a92ce
  download sonar-scanner-cli "$scanner" 4d0e8b2631974c90427a4085dd6ca8be7e3587de2055a69a96d020941e3a629e
  sudo sysctl -w vm.max_map_count=524288
  if (( $(ulimit -Hn) < 131072 )); then
    sudo prlimit --pid "$$" --nofile=131072:131072
  fi
  ulimit -Sn 131072
  "$sonar" start
  exit
fi
cleanup() {
  if [[ $? != 0 ]]; then
    tail -n 15 "$work/$server/logs/"{sonar,web,es,ce}.log || true
  fi
  "$sonar" stop
}
trap cleanup EXIT
python ci/sonar.py "$work/sonar-scanner-8.5.0.16571/bin/sonar-scanner"
