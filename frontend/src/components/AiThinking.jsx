import { useEffect, useState } from 'react';
import { Sparkles, Shuffle } from 'lucide-react';
import { getItems } from '../api';
import { ItemCard } from './ItemList';

// Rough timeline of an AI search, so the wait reads as progress.
const STEPS = [
  { after: 0, text: 'Je reformule ta question…' },
  { after: 4, text: 'Je fouille dans tes likes…' },
  { after: 7, text: 'Je lis les contenus trouvés…' },
  { after: 11, text: 'Je rédige la réponse…' },
  { after: 25, text: 'Encore un instant, le modèle réfléchit…' },
];

const ROTATE_SECONDS = 6;

export default function AiThinking() {
  const [elapsed, setElapsed] = useState(0);
  const [randomItems, setRandomItems] = useState([]);
  const [index, setIndex] = useState(0);

  useEffect(() => {
    const timer = setInterval(() => setElapsed((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    getItems({ sort: 'random', perPage: 12 })
      .then((data) => setRandomItems(data.items || []))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (elapsed > 0 && elapsed % ROTATE_SECONDS === 0) {
      setIndex((i) => i + 1);
    }
  }, [elapsed]);

  const step = [...STEPS].reverse().find((s) => elapsed >= s.after);
  const item = randomItems.length ? randomItems[index % randomItems.length] : null;

  return (
    <div className="mb-4 space-y-4">
      <div className="bg-purple-50 border border-purple-200 rounded-xl p-4">
        <div className="flex items-center gap-2">
          <Sparkles className="w-4 h-4 text-purple-600 animate-pulse" />
          <span className="text-sm font-semibold text-purple-700">{step.text}</span>
          <span className="ml-auto text-xs text-purple-400 tabular-nums">{elapsed} s</span>
        </div>
        <div className="mt-3 h-1 rounded-full bg-purple-100 overflow-hidden">
          <div className="h-full w-1/3 rounded-full bg-purple-400 ai-thinking-bar" />
        </div>
      </div>

      {item && (
        <div>
          <div className="flex items-center gap-1.5 mb-2 text-xs font-medium text-gray-500">
            <Shuffle className="w-3 h-3" />
            En attendant, un like au hasard
            <button
              onClick={() => setIndex((i) => i + 1)}
              className="ml-auto text-purple-600 hover:text-purple-800"
            >
              Un autre
            </button>
          </div>
          <div key={item.id} className="ai-thinking-fade">
            <ItemCard item={item} />
          </div>
        </div>
      )}
    </div>
  );
}
