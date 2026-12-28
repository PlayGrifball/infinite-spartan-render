# The Ekur fork commit the image builds; the final stage writes it next to the scripts, for the render ids
ARG EKUR_COMMIT=df0e7ecc3bfed8952ce824b838923b67fa1053af
# The commit of Grif (PlayGrifball/GrifballWebApp, public) whose replay scene records a match for its Blender file (blender/theater/record):
# moved by hand, when the site's replay has changed in a way the files should too
ARG GRIF_COMMIT=91c9d075206263ec64fa3b8438ed89d19dbd72fa
FROM mcr.microsoft.com/dotnet/sdk:11.0 AS build
WORKDIR /src
COPY global.json InfiniteSpartanRender.slnx ./
COPY src/InfiniteSpartanRender/InfiniteSpartanRender.csproj src/InfiniteSpartanRender/
RUN dotnet restore src/InfiniteSpartanRender/InfiniteSpartanRender.csproj
COPY src/ src/
RUN dotnet publish src/InfiniteSpartanRender/InfiniteSpartanRender.csproj -c Release -o /out --no-restore

# Ekur needs Blender 5.x; its manifest says 4.3+. Built from the PlayGrifball fork, which adds the energy sword blade
# shader (upstream dumps it as an empty Unknown material).
FROM debian:trixie-slim AS blender
ARG BLENDER_SHA256=8019580ee1b7262e505f4196a00237ccf743c88d205b38d34201510676e60b09
ARG EKUR_COMMIT
RUN apt-get update && apt-get install -y --no-install-recommends curl xz-utils ca-certificates git libxi6 libxxf86vm1 libxfixes3 libxrender1 libgl1 libxkbcommon0 libsm6 libegl1 libx11-6 libxext6 libdbus-1-3 \
    && rm -rf /var/lib/apt/lists/*
# download.blender.org is blocked from the cluster's network; these mirrors carry the same release (checked by its hash), asked in turn as each
# of them is away at times.
RUN for mirror in https://mirror.clarkson.edu/blender https://mirrors.ocf.berkeley.edu/blender https://mirrors.dotsrc.org/blender https://ftp.halifax.rwth-aachen.de/blender; do \
        curl -fsSL --connect-timeout 20 --speed-limit 100000 --speed-time 30 -o /tmp/blender.tar.xz "$mirror/release/Blender5.0/blender-5.0.1-linux-x64.tar.xz" \
            && echo "${BLENDER_SHA256}  /tmp/blender.tar.xz" | sha256sum -c - && break; \
        rm -f /tmp/blender.tar.xz; \
    done \
    && test -s /tmp/blender.tar.xz \
    && mkdir /opt/blender && tar -xJf /tmp/blender.tar.xz -C /opt/blender --strip-components=1 && rm /tmp/blender.tar.xz
RUN git clone https://github.com/PlayGrifball/ekur /opt/ekur && git -C /opt/ekur checkout "${EKUR_COMMIT}" \
    && git -C /opt/ekur submodule update --init --recursive
RUN cd /opt/ekur/addon && HOME=/tmp/h /opt/blender/blender --command extension build --output-dir /tmp \
    && HOME=/opt/blenderhome /opt/blender/blender --command extension install-file -r user_default /tmp/ekur-*.zip
COPY blender/bake.py /tmp/bake.py
RUN HOME=/opt/blenderhome /opt/blender/blender -b --python /tmp/bake.py
# Enable Ekur once as spartan.py does, so the extensions' compat cache (.cache/compat.dat) is already current: otherwise
# the first enable in each container rewrites it, which fails on a read-only root. The cache keeps the manifest's mtime
# to the nanosecond, and copying into the later stages keeps only whole seconds, so round every mtime down first.
RUN find /opt/blenderhome -exec sh -c 'for f; do touch -h -m -d "@$(stat -c %Y "$f")" "$f"; done' _ {} +
RUN BLENDER_USER_RESOURCES=/opt/blenderhome/.config/blender/5.0 HOME=/tmp/h /opt/blender/blender -b --factory-startup \
    --python-expr 'import addon_utils; addon_utils.enable("bl_ext.user_default.ekur", default_set=True)' \
    && chmod -R a+rX /opt/blenderhome

# The in-cluster runner for the integration tests (--target runner; .github/workflows/runner-image.yml): GitHub's runner
# image plus the .NET SDK and the same Blender, Ekur extension and libraries as the service image, so a job renders
# for real from the data volume the service itself uses. No secrets, hooks or credentials of its own.
FROM ghcr.io/actions/actions-runner:2.339.0@sha256:10b27a808cadac719f97ba54e0aad3f97de2809fae33a9d7c0e7173147952359 AS runner
USER root
RUN apt-get update && apt-get install -y --no-install-recommends git curl libxi6 libxxf86vm1 libxfixes3 libxrender1 libgl1 libxkbcommon0 libsm6 libegl1 libx11-6 libxext6 libdbus-1-3 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /usr/share/dotnet /usr/share/dotnet
COPY --from=blender /opt/blender /opt/blender
COPY --from=blender /opt/ekur/assets /opt/ekur/assets
COPY --from=blender /opt/blenderhome /opt/blenderhome
ENV DOTNET_ROOT=/usr/share/dotnet \
    PATH=/usr/share/dotnet:$PATH \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_NOLOGO=1 \
    BLENDER_USER_RESOURCES=/opt/blenderhome/.config/blender/5.0
USER runner

# The court GLB's post-export step (blender/optimize): Node and the modules package-lock.json pins (npm checks each against
# its integrity hash), installed here so that nothing is fetched when a court is exported. Docker Hub's image comes
# through the mirror that carries the same digest.
FROM mirror.gcr.io/library/node:24.24.0-trixie-slim@sha256:dba4ec110a0d6a2f5c030319586a231e634325e344b80577e25f9cbf303aa6f7 AS optimize
WORKDIR /opt/optimize
COPY blender/optimize/package.json blender/optimize/package-lock.json ./
RUN npm ci --ignore-scripts --omit=dev

# The match recorder (blender/theater/record): Grif's replay scene and what it needs as one file for Node. esbuild's program is a package of its own,
# which npm checks against the lockfile; no install script runs.
FROM optimize AS record
ARG GRIF_COMMIT
WORKDIR /opt/record
ADD https://codeload.github.com/PlayGrifball/GrifballWebApp/tar.gz/${GRIF_COMMIT} /tmp/grif.tar.gz
RUN mkdir /opt/grif && tar -xzf /tmp/grif.tar.gz -C /opt/grif --strip-components=1 --wildcards '*/grifballwebapp.client/src/app'
COPY blender/theater/record/package.json blender/theater/record/package-lock.json ./
RUN npm ci --ignore-scripts --omit=dev
COPY blender/theater/record/ ./
RUN node build.mjs /opt/grif /opt/record.mjs

FROM mcr.microsoft.com/dotnet/aspnet:11.0
RUN apt-get update && apt-get install -y --no-install-recommends libxi6 libxxf86vm1 libxfixes3 libxrender1 libgl1 libxkbcommon0 libsm6 libegl1 libx11-6 libxext6 libdbus-1-3 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=blender /opt/blender /opt/blender
COPY --from=blender /opt/ekur/assets /opt/ekur/assets
COPY --from=blender /opt/blenderhome /opt/blenderhome
WORKDIR /app
COPY --from=build /out .
COPY blender/ blender/
COPY --from=optimize /usr/local/bin/node /usr/local/bin/node
COPY --from=optimize /opt/optimize/node_modules blender/optimize/node_modules
COPY --from=record /opt/record.mjs blender/theater/record.mjs
# The Ekur commit joins the render ids (RenderService): another Ekur renders everything again
ARG EKUR_COMMIT
RUN echo "${EKUR_COMMIT}" > blender/ekur.version
# The extension lives in the HOME Blender is started with; the runner sets HOME to a work dir, so point
# Blender at the installed copy through its user-resources variable instead.
ENV BLENDER_USER_RESOURCES=/opt/blenderhome/.config/blender/5.0 \
    ASPNETCORE_URLS=http://+:8080
USER 1654
EXPOSE 8080
ENTRYPOINT ["dotnet", "InfiniteSpartanRender.dll"]
