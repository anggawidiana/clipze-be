import {
  CallHandler,
  ExecutionContext,
  Injectable,
  NestInterceptor,
} from '@nestjs/common';
import { unlinkSync } from 'node:fs';
import { Observable, finalize } from 'rxjs';

interface UploadedFileLike {
  path?: string;
}

interface RequestWithUploads {
  file?: UploadedFileLike;
  files?: UploadedFileLike[] | Record<string, UploadedFileLike[] | undefined>;
}

function collectUploadPaths(request: RequestWithUploads): string[] {
  const paths: string[] = [];

  if (request.file?.path) {
    paths.push(request.file.path);
  }

  if (Array.isArray(request.files)) {
    for (const file of request.files) {
      if (file?.path) {
        paths.push(file.path);
      }
    }
  } else if (request.files) {
    for (const files of Object.values(request.files)) {
      if (!Array.isArray(files)) {
        continue;
      }

      for (const file of files) {
        if (file?.path) {
          paths.push(file.path);
        }
      }
    }
  }

  return paths;
}

/**
 * Removes temporary Multer uploads (logo/poster) when the request finishes,
 * including when the DTO is rejected by `ValidationPipe` before the service
 * runs. Files already moved into the campaign directory no longer exist at
 * the temp path, so cleanup is a no-op for them.
 */
@Injectable()
export class CampaignAssetCleanupInterceptor implements NestInterceptor {
  intercept(context: ExecutionContext, next: CallHandler): Observable<unknown> {
    const request = context.switchToHttp().getRequest<RequestWithUploads>();

    return next.handle().pipe(
      finalize(() => {
        // Collect at finalize time: the inner FileFieldsInterceptor populates
        // `request.files` after this interceptor has run.
        for (const filePath of collectUploadPaths(request)) {
          try {
            unlinkSync(filePath);
          } catch {
            // Already moved or removed; nothing else to clean up.
          }
        }
      }),
    );
  }
}
