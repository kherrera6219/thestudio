import { Panel } from "../../../components/panel";
import { studioAssetUrl, type StudioAsset } from "../../../lib/api-client";
import { usd } from "../../../lib/studio";

export function AssetLibrary({
  productionId,
  assets,
  total,
  onMore,
}: {
  productionId: string;
  assets: StudioAsset[];
  total: number;
  onMore: () => void;
}) {
  return (
    <Panel title="Made so far">
      {assets.length === 0 ? (
        <p className="muted">Images, takes and sound appear here as they are made.</p>
      ) : (
        <ul className="asset-list" aria-label="Assets">
          {assets.map((asset) => (
            <li key={asset.asset_id}>
              <a href={studioAssetUrl(productionId, asset.asset_id)} target="_blank" rel="noreferrer">
                {asset.kind} {asset.role}
                {asset.shot_id ? ` (${asset.shot_id})` : ""}
              </a>
              <span className="muted">
                {[asset.provider, asset.model].filter(Boolean).join(" / ") || "Made by the studio"}
                {asset.duration_s ? `, ${asset.duration_s} s` : ""}
              </span>
              <span>{usd(asset.cost_usd)}</span>
            </li>
          ))}
        </ul>
      )}
      {total > assets.length && (
        <div className="pagination-bar">
          <span className="muted">
            The newest {assets.length} of {total} files
          </span>
          <button type="button" className="secondary-button" onClick={onMore}>
            Show more
          </button>
        </div>
      )}
    </Panel>
  );
}
