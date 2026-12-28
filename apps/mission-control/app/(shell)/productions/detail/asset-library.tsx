import { Panel } from "../../../components/panel";
import { TechnicalName } from "../../../components/technical-name";
import { studioAssetUrl, type StudioAsset } from "../../../lib/api-client";
import { madeWith } from "../../../lib/names";
import { plainName } from "../../../lib/producer";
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
                {plainName(`${asset.kind} ${asset.role}`)}
                {asset.shot_id ? ` (shot ${asset.shot_id})` : ""}
              </a>
              <span className="muted">
                {madeWith(asset.provider, asset.model) || "Made by the studio"}
                {asset.duration_s ? `, ${asset.duration_s} s` : ""}
{" "}
                <TechnicalName code={asset.model} />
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
