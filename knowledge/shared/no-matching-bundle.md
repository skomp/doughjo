# No bundle for the wish

For a wish that nothing on offer fits, and for a person who would rather make a bundle of their own,
which is fine even if something fits. This ends with their answer, never with a recipe.

If a bake is `active` or `paused`, it comes first. Offer to go on with it, and leave this for
later or for another conversation.

## Look at what is here

`doughjo bundle list` shows what is installed, also what no catalogue lists any more. Exit 3: nothing is.

**They ask for a bundle of their own:** that is the yes to developing one. Leave out the next two
sections. If something that is installed or on offer fits, say so in one sentence, so that they know,
and go on with "After a yes". They do not have to give a reason.

**They want to go on with a bundle they have begun, or to change one of their own:** call
`doughjo-authoring:continue` or `doughjo-authoring:maintain`, if it is in your list of skills. If not, say
what "After a yes" says about the missing plugin.

**Else, if something installed fits the wish:** say that it is here, and ask whether to use it. After a
yes, go on with `/doughjo:bundle` to select it.

## Say what was searched

Look at `sources` in the answer of `doughjo catalog discover`. The `status` of each list says how far the
search went.

- **Every list is `fresh`, and no `warnings` say that an entry was skipped or not shown:** "I didn't
  find a match in your catalogues." Say in a sentence what they do have.
- **Anything else:** the search was incomplete. Say so, and name the list that is missing or old, by its
  `id`:
  - `stale`: only an older copy could be read. Say from when (`fetched_at`).
  - `unavailable`: it did not answer or is not there.
  - `auth_failed`: it refused access. The person needs read access through their own `git`. Never ask
    for a password or a key.
  - `invalid`: the list itself is faulty. Whoever keeps it has to correct it.
  - `warnings` that an entry was skipped or not shown, also in a list that is `fresh`: what they wish
    for could be in it.

With `--offline`, `fresh` can be a copy from earlier. Then say that you have not looked for newer ones.

Never say that there is no such bundle. You know these lists only.

## Offer, and wait

Ask one question: whether you should develop a bundle for it together. Say with it that this means
talking about what they want and trying it out, and that the bundle is kept on their computer and is
not published. If something on offer comes near, name it as a choice, too.

If the search was incomplete, the same question also has the other way:

- fetch the lists again with `doughjo catalog refresh`, then compare the wish once more;
- repair or replace the list that failed: go on with `/doughjo:catalog`.

Only a clear yes to developing one is a yes. After a no, change nothing and leave it at that.

## After a yes

Look into your list of skills for `doughjo-authoring:create`.

- **It is there:** call it, with the wish in the person's words and their language. It leads from here.
- **It is not there, or the call fails:** say that this needs a separate plugin, `doughjo-authoring`,
  and that they can install it themselves, in a terminal:
  `claude plugin marketplace update doughjo`, then `claude plugin install doughjo-authoring@doughjo`.
  If the first one does not know `doughjo`: `claude plugin marketplace add skomp/doughjo`. Afterwards they
  type `/reload-plugins` or open a new conversation, and say their wish again. Then stop. Name no other
  address or command. Do not install it, and do not begin the work yourself as if it were there.

## No recipe instead

**Give no recipe, no amount, no temperature and no procedure for the wish:** not as a start, not as an
example, not from general knowledge, and not made from the bundle of another product. This holds after a
yes, after a no, without the plugin, and also once this guide is done. It ends only when
`doughjo-authoring:create`, `doughjo-authoring:continue` or `doughjo-authoring:maintain` has really been
started. There a starting recipe is worked out with its sources and assumptions, and approved as a spec.

If the person asks for one anyway, say: "Claude can do that outside Doughjo. But it would be neither
checked nor recorded here." Do not add one to that message.
