import { createElement as el } from 'react';
import { createRoot } from 'react-dom/client';
import { MastraReactProvider, useChat } from '@mastra/react';

function Viewer() {
  const chat = useChat({
    agentId: 'tester', threadId: 'thread', resourceId: 'viewer',
    enableThreadSignals: true, withInitialHistory: { perPage: 2 },
  });
  const view = {
    waiting: chat.isAwaitingToolApproval,
    ids: chat.messages.map(m => m.id),
    parts: chat.messages.flatMap(m => m.content.parts),
    hasMore: chat.initialHistoryPagination?.hasMore,
    run: chat.activeRunId,
  };
  return el('pre', null, JSON.stringify(view));
}

createRoot(document.getElementById('app')).render(
  el(MastraReactProvider, { baseUrl: location.origin }, el(Viewer)),
);
