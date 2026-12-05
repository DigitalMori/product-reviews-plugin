# Product Reviews

Customer reviews with star ratings on product pages, a moderation queue and rich-result markup for Google. The core is untouched.

## How it works
- The reviews panel is added to every product page by the plugin's storefront script: stars and distribution, the reviews (most recent first, 10 at a time) and the review form.
- **Who can review**: a signed-in customer with a verified email address and a shipped or completed order containing the product. Their review carries the *Verified purchase* badge. Turn off *Only buyers can review* to let any signed-in customer review (those reviews get no badge).
- One review per customer per product. A customer can delete their own review; the account's reviews are erased with the account.
- **Moderation**: by default every review waits in the queue (back office > Product reviews). Approve or reject by stated rules (abuse, spam, off-topic), never by how positive a review is: the EU Omnibus directive (2019/2161) forbids selective publication. *Publish reviews without approval* skips the queue.
- **Google**: when a product has approved reviews the page carries `Product` + `aggregateRating` JSON-LD, which can show stars in search results.
- Only the first name and the initial of the surname are shown; no other personal data is published.

## Review request emails
- When an order ships (`order.status_changed` to *shipped* or *completed*) one request is scheduled for 7 days later (*Ask for a review after (days)*; 0 turns the emails off).
- One email per order, listing up to 3 products the customer has not reviewed yet, each linking to its page. The order must still be shipped or completed when the email is due.
- Sent only to active customers with a verified address who agreed to marketing email (*Ask only customers who accept marketing email*). Whether you may write to the others depends on your legal basis: confirm it before turning that off.
- Every email has a link to stop review requests (a confirmation page: a mail scanner opening the link does not unsubscribe anyone); the choice lasts for later orders too.
- The plugin sends them from a thread inside the app process (every 10 minutes). With several worker processes each runs its own thread, and the same request could be sent twice: run it with one worker or turn the emails off.

## Limits
- Stars appear on the product page, not yet on product cards or listings (that needs a core extension point for cards).
- The JSON-LD is added by the page script. If the core later emits its own `Product` markup, merge them.
- No replies from the shop and no "helpful" votes.

## Tests
`pytest app/plugins/product_reviews/tests`
