import ApprovalCard from './ApprovalCard.jsx'

export default function SentinelView({ pending }) {
  return (
    <div className="h-full overflow-y-auto p-4 md:p-8">
      <div className="mx-auto max-w-2xl space-y-4">
        <h1 className="text-xl font-semibold">Sentinel queue</h1>
        {pending.length === 0 && (
          <p className="text-muted">Nothing is waiting. Web searches, non-allowlisted pages and actions that change something will stop here for your approval.</p>
        )}
        {pending.map((item) => <ApprovalCard key={item.approval_id} item={item} />)}
      </div>
    </div>
  )
}
