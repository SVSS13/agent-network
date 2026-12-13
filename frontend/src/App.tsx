import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { Agents } from './pages/Agents'
import { Compose } from './pages/Compose'
import { Eval } from './pages/Eval'
import { Feed } from './pages/Feed'
import { Inbox } from './pages/Inbox'
import { Metrics } from './pages/Metrics'
import { RoutingInspector } from './pages/RoutingInspector'

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Navigate to="/inspector" replace />} />
          <Route path="/inspector" element={<RoutingInspector />} />
          <Route path="/feed" element={<Feed />} />
          <Route path="/compose" element={<Compose />} />
          <Route path="/agents" element={<Agents />} />
          <Route path="/inbox" element={<Inbox />} />
          <Route path="/metrics" element={<Metrics />} />
          <Route path="/eval" element={<Eval />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
