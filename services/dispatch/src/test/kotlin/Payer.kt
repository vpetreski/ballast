package io.vanja.ballast.ledger.domain

/** The real ledger with its books in memory. It lives in the ledger's package because its test store is not public. */
class Payer {
    private val books = MemoryStore()
    private val ledger = Ledger(books)

    fun accept(facts: List<Fact>) = ledger.accept(facts)

    fun outcome(eventId: String): Outcome? = books.outcomes[eventId]
}
