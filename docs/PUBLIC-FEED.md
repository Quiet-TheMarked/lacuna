# Public read-only report feed v1

GET `/api/v1/reports` on the existing publication origin. No authentication or account/profile data. Response schema: `lacuna.public.reports.v1`; `items` contains stable article URLs, title, standfirst summary, category, first publication and update dates, source publication dates, actual locations, relevance, source links and reporting method. This is reporting, not raw extracted feed entries.

Optional query parameters: `topics=finance,science`, `keywords=climate`, `places=BR-SP-SAO`, `style=full`, `broad=true`. `places` explicitly ranks selected localities without discarding broader reports. `broad=true` temporarily disables locality ranking. Empty/missing `places` leaves geographic personalization off. Stable known IDs: `BR`, `BR-SP`, `BR-SP-SAO`, `BR-SP-SAO-CAMPO` (neighborhood-specific reporting remains sparse). Manual place names are accepted for matching but do not establish actual source coverage. No device/IP location lookup is used.

Publication/source/event dates are separate. Locations mark established coverage, not reader residence. Missing local coverage falls back to the broader edition; consumers must not invent local stories. `sources` is a document list, not independent confirmation. Future Vitrine Digital integration is independently authorized; no cross-project coupling or private reader data is exposed by this endpoint.

Example: `/api/v1/reports?places=BR-SP-SAO&topics=finance`. Consumers should cache for five minutes and follow the returned article/source links. New output depends on production availability; hosted saved reporting remains readable when the worker is offline. This version is GET-only and excludes private objectives, profile data and source archives.
