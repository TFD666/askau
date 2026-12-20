"""Simulated bank content portal + mock content API (Point 1).

DEMONSTRATION ONLY. This stands in for a future, authorised AU Small Finance Bank content API. It does not
represent any real AU Bank endpoint, schema or credential. The initial content is a bootstrap import of the
Dec 18 2026 public-website crawl, labelled as such; it carries no bank approval record.

The portal owns content governance (drafts, maker-checker approval, publication, withdrawal, restoration).
AskAU only reads published content through the mock content API (askau.sync), never this database.
"""
