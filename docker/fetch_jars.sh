#!/usr/bin/env bash
# Fetches the jars of a pom.xml from Maven Central for the image build (Dockerfile). Maven Central sometimes
# refuses downloads for a while (429 Too Many Requests): then wait and try again. Maven keeps what it already
# has, so a new try only fetches the rest. Any other error (e.g. a version that doesn't exist) fails at once.
# Usage: fetch_jars.sh <pom.xml> <output directory>
set -euo pipefail
pom=$1 out=$2
log=$(mktemp); trap 'rm -f "$log"' EXIT
for pause in ${FETCH_PAUSES:-15 30 60 120} end; do
  if mvn -q -f "$pom" dependency:copy-dependencies -DoutputDirectory="$out" 2>&1 | tee "$log"; then exit 0; fi
  grep -q 'Could not transfer' "$log" || exit 1
  [ "$pause" = end ] && break
  echo "fetch_jars: download refused or interrupted, next try in $pause s" >&2
  sleep "$pause"
done
echo "fetch_jars: still failing after several tries, giving up" >&2
exit 1
