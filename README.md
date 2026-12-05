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

## Stars on listings, shop replies, helpful votes
- **Cards**: stars and count appear on product cards (catalog, carousels, saved layouts). This needs the core extension point on cards: `data-product-id` on the card and an empty `[data-product-card-extras]` slot inside it. One batched call (`GET /ratings?ids=`, up to 60 products, cached 60 s) serves a whole page.
- **Shop replies**: staff answer a review from the moderation page (`product_reviews:moderate`); the reply shows under the review while it is published.
- **Helpful votes**: signed-in customers mark a published review of someone else as helpful, once each, and can take it back. Guests see the count.
- Replies and votes live in two new tables (`product_review_replies`, `product_review_votes`), created when the plugin is enabled; existing reviews are untouched.

## Limits
- Needs a core with the card extension point; on an older core the product-page panel works and the cards simply show no stars.
- The JSON-LD is added by the page script. If the core later emits its own `Product` markup, merge them.

## Tests
`pytest app/plugins/product_reviews/tests`
