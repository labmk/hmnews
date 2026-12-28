# Security policy

## Reporting

Use the **Report a vulnerability** form on the Security tab of this repository on GitHub. It is
private. Please do not open a public issue for a hole.

## Supported versions

Only the newest release gets fixes.

## What HMNews protects

- Every route except health, the contract document and static files checks HMC's token itself. It
  does not rely on a proxy in front of it.
- A person's rules and threads are theirs. The household's are written by admins only.
- The worker never reaches your home network on a feed's say-so. Every address, and every
  redirect hop, must be public, or the fetch is refused.
- The RSS feeds answer without sign-in only when no address on the request is public. From the
  internet they answer 404.
- `metrics` answers private callers only.
- The app holds no model key. Every model call goes through HMC's gateway.
- Outputs carry a summary and links, never article text. What is sent to other apps is the
  summary, its facts and the source links.

## What is accepted

- A hosted summary model is sent short excerpts of articles. That is the household's choice in HMC.
- News sites see the app's requests. The app honours `robots.txt`.
- A feed's address, and the page behind it, are whatever the admin adds.
