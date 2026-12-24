"""Study-only Gen10 ordering witness. Tokens are inert, not pixels, resources,
GPU fences, an API or a historic seed/cadence. No engine modules are imported.
"""
from dataclasses import dataclass

B352, B416, B448, B449, B512 = (7346087, 8681740, 9349566, 9370435, 10685218)
PROFILE = 'neutral-FHD-source-row'


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


@dataclass(frozen=True)
class Token:
    owner: str
    slot: str
    value: str
    epoch: int
    profile: str = PROFILE


@dataclass(frozen=True)
class Ticket:
    epoch: int
    owner: str
    occurrence: int
    serial: int
    attachment: str
    prior: Token


@dataclass(frozen=True)
class Fence:
    ticket: Ticket
    complete: bool


@dataclass(frozen=True)
class ReaderReceipt:
    epoch: int
    occurrence: int
    token: Token


class Witness:
    """Explicit finite synthetic schedule, sequential epochs only, no real seek.
    Caller must supply a distinguishable neutral prior; never synthesize one.
    Source tick identifies phase; only caller-selected epochs trigger events.
    The retained state changes only after a complete epoch; abort leaves it.
    """
    def __init__(self, ticks, neutral_prior):
        need(type(ticks) is tuple and len(ticks) >= 5 and
             all(type(t) is int for t in ticks) and ticks[0] == B352 and
             ticks[-1] == B512 and all(a < b for a,b in zip(ticks,ticks[1:])) and
             all(t in ticks for t in (B416,B448,B449)), 'explicit synthetic boundary schedule required')
        need(type(neutral_prior) is Token and neutral_prior.owner == '512' and
             type(neutral_prior.slot) is str and neutral_prior.slot and
             type(neutral_prior.value) is str and neutral_prior.value and neutral_prior.epoch == -1 and
             neutral_prior.profile == PROFILE, 'explicit neutral prior required, not historical seed')
        self.ticks = ticks
        self.prior, self.final, self.last_reader = neutral_prior, None, None
        self.next_epoch, self.serial = 0, 0
        self.active = None

    def begin(self, epoch, tick, profile):
        need(self.active is None and type(epoch) is int and epoch == self.next_epoch and
             epoch < len(self.ticks) and type(tick) is int and self.ticks[epoch] == tick and profile == PROFILE,
             'unknown epoch/tick/profile or seek; neutral replay requires new witness')
        self.active = (epoch, tick)
        self.current, self.pending_final = self.prior, self.final
        self.pending = self.completed = self.reader = None
        self.stage = 'write512' if tick < B449 else ('bug' if tick < B512 else 'release')

    def write(self, owner, occurrence, prior, attachment):
        need(self.active is not None and self.pending is None and
             owner in ('512','1024') and self.stage == 'write'+owner, 'incorrect source owner/order')
        expected = 146740 if owner == '1024' else (140392 if self.active[1] < B416 else 148108)
        need(type(occurrence) is int and occurrence == expected, 'wrong actual source producer occurrence')
        need(type(prior) is Token and prior is self.current and prior.profile == PROFILE and
             prior.owner == '512', 'read exact prior/current token for this phase')
        need(type(attachment) is str and attachment and attachment != prior.slot and attachment != self.prior.slot and
             (self.pending_final is None or attachment != self.pending_final.slot), 'attachment aliases read/retained storage')
        self.serial += 1
        self.pending = Ticket(self.active[0], owner, occurrence, self.serial, attachment, prior)
        return self.pending

    def complete(self, ticket, fence, value):
        need(self.stage != 'failed' and self.pending is not None and ticket is self.pending and
             type(fence) is Fence and fence.ticket is ticket, 'missing or stale completion fence')
        if fence.complete is False:
            self.stage = 'failed'
            raise ValueError('failed writer requires abort; cannot rotate')
        need(fence.complete is True, 'invalid synthetic fence disposition')
        need(type(value) is str and value and value != ticket.prior.value, 'distinguishable neutral sentinel required')
        token = Token(ticket.owner, ticket.attachment, value, ticket.epoch)
        self.pending = None
        self.completed = token
        if ticket.owner == '512':
            self.current = token
            self.stage = 'write1024' if B448 <= self.active[1] < B449 else 'direct'
        else:
            self.pending_final = token
            self.stage = 'bug'
        return token

    def consume(self, role, occurrence, token):
        need(self.active is not None and self.pending is None and self.stage == role,
             'incorrect or premature reader')
        if role == 'direct':
            need(occurrence == (139948 if self.active[1] < B416 else 145860), 'wrong actual direct reader')
            need(token is self.current and token is self.completed and token.owner == '512', 'direct reads completed current only')
        elif role == 'bug':
            need(occurrence == 229848, 'wrong actual bug gate')
            need(self.active[1] < B512 and token is self.pending_final and token is not None and
                 token.owner == '1024', 'bug requires retained 1024 result')
        else:
            raise ValueError('unknown reader role')
        self.reader = ReaderReceipt(self.active[0], occurrence, token)
        self.stage = 'done'
        return self.reader

    def release(self, token, last_reader_done):
        need(self.active is not None and self.stage == 'release' and self.active[1] == B512 and
             token is self.pending_final and token is not None and
             type(last_reader_done) is ReaderReceipt and last_reader_done is self.last_reader and
             last_reader_done.token is token and last_reader_done.epoch == self.active[0]-1 and
             last_reader_done.occurrence == 229848,
             'cannot release before end of actual consumer interval and completed reader')
        self.pending_final = None
        self.stage = 'done'

    def finish(self):
        need(self.active is not None and self.stage == 'done' and self.pending is None,
             'incomplete epoch cannot rotate or retire')
        self.prior, self.final = self.current, self.pending_final
        if self.reader is not None and self.reader.occurrence == 229848:
            self.last_reader = self.reader
        if self.final is None:
            self.last_reader = None
        self.next_epoch += 1
        self.active = None

    def abort(self):
        need(self.active is not None, 'no active epoch')
        self.active = self.pending = self.completed = self.reader = None
        self.current, self.pending_final = self.prior, self.final
