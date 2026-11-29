import {
  CallHandler,
  ExecutionContext,
  Injectable,
  NestInterceptor,
} from '@nestjs/common';
import { unlinkSync } from 'node:fs';
import { Observable, catchError, throwError } from 'rxjs';

interface RequestWithUpload {
  file?: { path?: string };
}

/**
 * Removes the temporary Multer upload when the request fails before the file
 * is moved into the Job directory (for example on DTO validation errors).
 */
@Injectable()
export class UploadCleanupInterceptor implements NestInterceptor {
  intercept(context: ExecutionContext, next: CallHandler): Observable<unknown> {
    const request = context.switchToHttp().getRequest<RequestWithUpload>();

    return next.handle().pipe(
      catchError((error: unknown) => {
        const filePath = request.file?.path;

        if (filePath) {
          try {
            unlinkSync(filePath);
          } catch {
            // The file was already moved or removed; nothing else to clean up.
          }
        }

        return throwError(() => error);
      }),
    );
  }
}
