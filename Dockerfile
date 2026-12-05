# Build image of the LOD-AM data pipeline (planning#4; pipeline planning#3).
# Runs the make stages (planning#5) identically on the owner's machine, in CI and on a server.
# The image holds tools only, no data: this checkout (mapping, scripts) is mounted
# at /work at run time; out/ (snapshots, releases) and .cache/zotero are written there. See docker/README.md.
#
#   docker build -t lod-am-pipeline .
#   docker run --rm --network host --user "$(id -u):$(id -g)" --env-file .env -v "$PWD:/work" \
#     lod-am-pipeline fetch snapshot release                     # on the data LXC (README.md)
#
# Every input is pinned: base images by digest (Dependabot), Python by lock file with hashes,
# Ontop + JDBC by mapping/pom.xml, Jena by shacl/pom.xml, knowledge-graph by commit. A knowledge-graph bump is a
# deliberate change (new shapes can reject data): change KG_COMMIT in its own PR.

# Ontop CLI + PostgreSQL JDBC driver, at the versions in mapping/pom.xml, and Apache Jena's
# command-line tools (SHACL validation) at the version in shacl/pom.xml, in separate directories
FROM maven:3.9.16-eclipse-temurin-17@sha256:1a352420f7aba21f5ad08df31bab55f74c013fb491f1ae8ab1dd7ff9ed698584 AS ontop
COPY mapping/pom.xml /build/pom.xml
RUN mvn -q -f /build/pom.xml dependency:copy-dependencies -DoutputDirectory=/opt/ontop/lib \
 && ls /opt/ontop/lib/ontop-cli-*.jar /opt/ontop/lib/postgresql-*.jar
COPY shacl/pom.xml /build/shacl/pom.xml
RUN mvn -q -f /build/shacl/pom.xml dependency:copy-dependencies -DoutputDirectory=/opt/jena/lib \
 && ls /opt/jena/lib/jena-shacl-*.jar /opt/jena/lib/slf4j-nop-*.jar

# Java runtime for Ontop and Jena
FROM eclipse-temurin:17.0.21.1_2-jre@sha256:d5ba8a33c5ed157816c148ec3010926438430d197cd435324c9ef17fd86df75f AS jre

# PostgreSQL 16 + PostGIS 3.6 (Debian trixie); materialize loads the dump into a throwaway cluster.
# (16-3.5 is still Debian bullseye, whose PostgreSQL apt repository is gone.)
FROM postgis/postgis:16-3.7@sha256:c493152a135059753aef4d8db20c9c55a11aaeae0768e8d7710c23df47be89f2
ARG KG_COMMIT=faac6b3f22ed3bf365c0560c4b46d2008252ad06
ARG KG_REPO=https://github.com/LOD-AM/knowledge-graph

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv git make curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

COPY --from=jre /opt/java/openjdk /opt/java/openjdk
COPY --from=ontop /opt/ontop/lib /opt/ontop/lib
COPY --from=ontop /opt/jena/lib /opt/jena/lib

COPY docker/requirements.txt /opt/requirements.txt
RUN python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir --require-hashes --only-binary=:all: -r /opt/requirements.txt

# knowledge-graph tools, shapes and vocabularies at a pinned commit, with the ontologies its
# checks read (CRM, CRMsci, CRMarchaeo, AFO, FaBiO) fetched now, not at run time
RUN git init -q /opt/knowledge-graph \
 && git -C /opt/knowledge-graph fetch -q --depth 1 "$KG_REPO" "$KG_COMMIT" \
 && git -C /opt/knowledge-graph checkout -q FETCH_HEAD \
 && bash /opt/knowledge-graph/tools/fetch_ontologies.sh \
 && chmod -R a+rX /opt/knowledge-graph

COPY docker/entrypoint.sh /usr/local/bin/lod-am-pipeline
# The mounted checkout belongs to the caller, the built-in knowledge-graph to root: git must read both
RUN chmod 755 /usr/local/bin/lod-am-pipeline \
 && git config --system --add safe.directory '*' \
 && useradd --uid 1000 --create-home lodam

ENV PATH=/opt/venv/bin:/opt/java/openjdk/bin:/usr/lib/postgresql/16/bin:$PATH \
    JAVA_HOME=/opt/java/openjdk \
    KG=/opt/knowledge-graph \
    ONTOP_LIB=/opt/ontop/lib \
    JENA_LIB=/opt/jena/lib \
    PG_BIN=/usr/lib/postgresql/16/bin \
    WORKDIR=/tmp
ARG PIPELINE_IMAGE=lod-am-pipeline:local
ENV PIPELINE_IMAGE=$PIPELINE_IMAGE

USER lodam
WORKDIR /work
ENTRYPOINT ["lod-am-pipeline"]
CMD ["release"]
