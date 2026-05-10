import Foundation

enum PolicyTemplate {
    static let defaultYAML = """
    # x2notion Import Policy (v1)
    # Safe edit guide:
    # - Change values, but keep key names.
    # - Patterns are Python regular expressions.
    # - After editing, click "Validate" in the app before running import.
    # - You can copy this whole block into an LLM and ask it to adjust the rules.
    version: 1

    selection:
      # Import tweets only when at least one media URL is present.
      require_media: true
      # Import only tweets with exactly this many media items.
      media_count_equals: 4

      # If false, date_from/date_to are ignored even when provided.
      respect_date_range: true

      # Exclude tweets when text starts with one of these patterns.
      excluded_prefix_patterns:
        - '^[A-Za-zÀ-ÿ0-9_]+(?:\\s+[A-Za-zÀ-ÿ0-9_]+)?\\s+—\\s+'

      # Exclude tweets when text matches anywhere in content.
      excluded_text_patterns: []

    title_extraction:
      # If a reply to this tweet contains a URL, prefer it over post URL.
      prefer_reply_url: true

      # Prefer URLs whose domain is not in excluded_domains.
      prefer_non_excluded_domain: true

      # Domains treated as "internal/social" and de-prioritized.
      excluded_domains:
        - x.com
        - twitter.com
        - t.co

      domain_cleanup:
        # "www.artist.com" -> "artist.com"
        strip_www: true
        # "my-studio_name.com" -> "My Studio Name"
        split_pattern: '[-_]+'
        ampersand_as_and: true

      fallback:
        # Fallback title source when no domain-derived title is available.
        source: tweet_text
        max_length: 80

      url_resolution:
        # Resolve short links (e.g. buff.ly, bit.ly) to final destination URL.
        enabled: true
        timeout_seconds: 5
        max_hops: 8
        shortener_domains:
          - t.co
          - buff.ly
          - bit.ly
          - tinyurl.com
          - ow.ly
          - goo.gl
          - is.gd
          - rebrand.ly
          - shorturl.at
        # If true, only unshorten URLs from shortener_domains.
        only_when_domain_matches_shortener: true
        # keep_original = keep short URL when unshortening fails.
        on_failure: keep_original
    """

    static let copyInstructions = """
    You are helping me edit an X-to-Notion import policy YAML.
    Requirements:
    - Keep schema version at 1.
    - Preserve key names and structure.
    - Return valid YAML only.
    - Explain what changed in 3-5 bullet points after the YAML.
    """
}
