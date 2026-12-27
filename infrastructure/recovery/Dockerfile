FROM restic/restic:0.18.0@sha256:4cf4a61ef9786f4de53e9de8c8f5c040f33830eb0a10bf3d614410ee2fcb6120 AS restic
FROM postgres:17-bookworm
COPY --from=restic /usr/bin/restic /usr/local/bin/restic
COPY --chmod=0555 recovery.sh /usr/local/bin/shop-dr
USER 10001:10001
ENTRYPOINT ["/usr/local/bin/shop-dr"]
CMD ["backup"]
