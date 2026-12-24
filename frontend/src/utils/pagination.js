/**
 * The page sizes the SPA asks the API for.
 *
 * `backend/utils/query.py` bounds every list endpoint (Q-01): a `per_page` that
 * is missing, unparsable or not positive now means the route's default page, and
 * anything above `MAX_PER_PAGE` is clamped to it. That closed the old
 * `?per_page=0` hole — one request that serialised a whole table — but it also
 * means a screen that wants "all of them" for a dropdown has to say how many it
 * means and stay under the ceiling.
 *
 * So a picker asks for the ceiling rather than for everything: it fills a
 * `<select>` with the accounts, taxes, customers or vendors the form can offer,
 * which is bounded by what a person can scroll through anyway. A screen that
 * needs more rows than this is a list, and a list pages.
 */

//: The most rows one page will hold, whatever was asked for. Mirrors
//: `MAX_PER_PAGE` in `backend/utils/query.py`.
export const MAX_PER_PAGE = 200;

//: What a picker asks for: the largest page the API will answer with.
export const PICKER_PAGE_SIZE = MAX_PER_PAGE;
