import { Route as RouteIcon } from 'lucide-react'
import { Page, Card } from './ui'

export default function DriverPage() {
  return (
    <Page icon={<RouteIcon size={22} />} title="My runs" intro="The runs assigned to you, stop by stop.">
      <Card>
        <p className="muted" style={{ margin: 0 }}>No runs are assigned to you yet. Once a dispatcher assigns a truck run, its stops, boxes and arrival times show here.</p>
      </Card>
    </Page>
  )
}
